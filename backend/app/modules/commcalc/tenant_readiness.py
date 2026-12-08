"""TENANT READINESS — the super admin's per-company ONBOARDING & INTEGRATIONS board (index §39.4). PURE.

OWNER (2026-11-28), verbatim: *"for teh superadmin dashboard need to add what files will be uploaded by which kind
of carrier then list all files to be check ed off what we upload, then it shoudl also have whinch integrations it
will HAVE"*.

THIS MODULE DECLARES NOTHING. It is a COMPOSER: every fact it shows already had one home, and the duplicate check
(CLAUDE.md build gate) found no surface that joined them, which is the only thing missing:

  · WHICH files, for WHICH kind of carrier → `commcalc.report_kind` (mig 1010/1028) read through
    `report_kinds.visible_kinds` (THE one visibility function) and `setup_documents.applicable_documents`.
    The platform's list is edited on Super Admin Toolbox → Carrier Documents; nothing is listed here.
  · WHETHER each file arrived              → `setup_documents.checklist`, whose verdict is `import_health.feed_status`
    over the kind's own evidence probes — the SAME verdict the tenant's setup wizard and the upload reminder read.
  · WHICH integrations, and live or not    → `connector_registry.visible` (mig 1014) for the set, and the tenant's own
    `connector_instances` row (+ its sweep-config status / credential presence, projected by the connectors
    endpoint) for whether it is actually connected.

EVERY TENANT, MEASURED AGAINST ITS OWN DECLARATION (CLAUDE.md 2026-10-30). A cross-tenant board is exactly where one
tenant's vocabulary leaks into another's answer, so `declaration` is a REQUIRED argument of every function here —
never a parameter with a house default behind it — and a tenant that has declared nothing is told so (`NOTICE_*`)
rather than shown another company's carrier documents. `harness_tenant_readiness.py` §E fails the build on both.

RULE TWO. Not one carrier, POS, vendor or tenant name appears here: the labels and hosts come from the registry rows
the caller passes, and the states below are the platform's own vocabulary.

NOT MONEY-TOUCHING and READ-ONLY: nothing in this module or its loader writes a row.
"""

# The connected-state vocabulary. One word per thing a super admin would DO about it, which is why
# "set up but nobody entered the password" is not folded into "not set up".
STATE_CONNECTED = "connected"            # it has run, and the last run did not fail
STATE_FAILING = "failing"                # it has run and the last run failed — set up, but not working
STATE_AWAITING_RUN = "awaiting_run"      # credentials are in, nothing has run yet
STATE_NO_CREDENTIALS = "no_credentials"  # the connector exists for this tenant, with no sign-in to use it
STATE_MANUAL_ONLY = "manual_only"        # a source with nothing to dispatch — its reports arrive by hand
STATE_NOT_SET_UP = "not_set_up"          # the tenant has no instance of it at all
STATES = (STATE_CONNECTED, STATE_FAILING, STATE_AWAITING_RUN, STATE_NO_CREDENTIALS, STATE_MANUAL_ONLY,
          STATE_NOT_SET_UP)
# A last_status that means the run did not work. The sweeps write their own words, so this matches on
# the stem rather than on a fixed list that the next sweep would not be in.
_FAIL_STEMS = ("err", "fail", "exception", "denied", "timeout", "refus")

NOTICE_NOTHING_DECLARED = ("This company has not declared a carrier or a POS yet, so the platform cannot say which "
                           "reports it owes. Declare them on the company's setup, then this list fills in.")
NOTICE_NO_DOCUMENTS = ("Nothing is declared for this company's carrier or business type yet. Add its documents on "
                       "Super Admin Toolbox → Carrier Documents and they appear here.")


def _s(v):
    return str(v or "").strip()


def declared_anything(declaration):
    """Has this tenant declared the vocabulary the registries measure it against? PURE."""
    d = declaration or {}
    return bool(d.get("carriers")) or bool(d.get("pos"))


# ── documents ─────────────────────────────────────────────────────────────────────────────────────────────────────
def document_summary(docs):
    """The counts the board shows per company. `complete` is about the REQUIRED documents only — the same question
    the setup gate asks, so the board and the gate cannot disagree about whether a company is set up."""
    rows = list(docs or [])
    req = [d for d in rows if d.get("required")]
    req_in = [d for d in req if d.get("uploaded")]
    return {"applicable": len(rows), "required": len(req),
            "arrived": len([d for d in rows if d.get("uploaded")]),
            "required_arrived": len(req_in),
            "missing_required": len(req) - len(req_in),
            "complete": bool(req) and len(req_in) == len(req)}


# ── integrations ──────────────────────────────────────────────────────────────────────────────────────────────────
def _failed(last_status):
    s = _s(last_status).lower()
    return bool(s) and any(stem in s for stem in _FAIL_STEMS)


def dispatches(instance):
    """Does this source have anything to RUN? Asked of the row's own structure, never of a vocabulary word: a
    `connector_instances` row with no `config_table` names no sweep config, so there is nothing to dispatch and
    nothing a sign-in would unlock — `commcalc/router.list_connectors` reads status and credentials out of that very
    table, and `automatable=false` is the operator's own statement of the same thing (implementation_spine
    .automation_for's `manual_only`). Spelling the placeholder slug instead would be RULE TWO's vendor word in code
    and would also miss a row that carries a slug but still has no config."""
    if not instance:
        return False
    return bool(_s(instance.get("config_table"))) and instance.get("automatable") is not False


def instance_state(instance):
    """The connected state of ONE source. PURE. `instance` is a `connector_instances` row as the connectors
    endpoint already projects it: its own columns plus `status` (the sweep-config schedule/last-run projection) and
    `creds` (PRESENCE of a sign-in — never a value; no secret reaches this module)."""
    if not instance:
        return STATE_NOT_SET_UP
    st = instance.get("status") or {}
    creds = instance.get("creds") or {}
    last_run = _s(st.get("last_run_at"))
    if last_run:
        return STATE_FAILING if _failed(st.get("last_status")) else STATE_CONNECTED
    if not dispatches(instance):
        # Not a gap to chase: a hand-uploaded source is working as intended, and asking for a sign-in it has
        # nowhere to put is the "fix the symptom" reading of a state that is simply not automated.
        return STATE_MANUAL_ONLY
    if creds.get("has_user") and creds.get("has_pass"):
        return STATE_AWAITING_RUN
    return STATE_NO_CREDENTIALS


def integrations(rows, declaration, caps, instances, posture=None, org_id=None):
    """WHICH INTEGRATIONS THIS COMPANY WILL HAVE, and whether each is live.

    The SET is `connector_registry.visible` — the same predicate every connector surface asks, so the board cannot
    offer a company a connector the product then refuses it (the 2026-09-21 defect). CONNECTED comes only from that
    company's own instances. An instance whose slug the registry does not know is LISTED with `registered: False`:
    the registry hides only what it knows, and a connector a tenant built for itself is still an integration it has.
    """
    from app.modules.commcalc import connector_registry as CR
    reg = list(rows or [])
    by_slug, loose = {}, []
    for inst in instances or []:
        # The connector this saved row DISPATCHES — its kind when that names one, else its own
        # address (§COMMCALC-109). `CR.resolve(sweep_kind)` alone read every row on the placeholder
        # kind as a connector the registry had never heard of, so a vendor portal the declaration
        # does not justify was listed here as one of the company's own integrations.
        row = CR.instance_connector(reg, inst)
        if row:
            # A registered connector is ONE integration however many rows point at it; the first wins.
            by_slug.setdefault(row["key"], inst)
            continue
        # A source the registry does not know is kept PER ROW, not folded under its slug. Several of them
        # legitimately share the non-dispatching placeholder slug that `POST /commcalc/connectors` defaults to,
        # and folding them lost every one but the first — two different vendors read as one integration.
        loose.append(inst)
    out = []
    for v in _visible(reg, declaration, caps, org_id, posture):
        inst = by_slug.get(v["key"])
        state = instance_state(inst)
        st = (inst or {}).get("status") or {}
        out.append({"key": v["key"], "label": v.get("label") or v["key"], "host": v.get("host"),
                    "kind": v.get("kind"), "registered": True, "applies": True, "why": "",
                    "provenance": v.get("provenance"),
                    "applies_to_carrier": list(v.get("applies_to_carrier") or []),
                    "applies_to_pos": list(v.get("applies_to_pos") or []),
                    "state": state, "connected": state in (STATE_CONNECTED, STATE_FAILING),
                    "enabled": bool((inst or {}).get("enabled")),
                    "last_run_at": st.get("last_run_at") or None, "last_status": st.get("last_status") or None,
                    "instance_label": _s((inst or {}).get("label")) or None})
    # A connector THIS COMPANY HAS SET UP that the registry says does not apply to it. Withholding it is right
    # on a tenant surface (it is not on offer) and WRONG here: a running sweep the declaration does not justify is
    # the 2026-09-21 defect seen from the other side, and only this board can see it. Reported, never dropped.
    offered_keys = {r["key"] for r in out}
    for key, inst in sorted(by_slug.items()):
        if key in offered_keys:
            continue
        sc = CR.scope(reg, declaration, key, caps, org_id, posture)
        state = instance_state(inst)
        st = inst.get("status") or {}
        out.append({"key": key, "label": sc.get("label") or key, "host": sc.get("host"),
                    "kind": sc.get("kind"), "registered": True, "applies": False,
                    "why": sc.get("why") or "", "provenance": None,
                    "applies_to_carrier": [], "applies_to_pos": [],
                    "state": state, "connected": state in (STATE_CONNECTED, STATE_FAILING),
                    "enabled": bool(inst.get("enabled")),
                    "last_run_at": st.get("last_run_at") or None, "last_status": st.get("last_status") or None,
                    "instance_label": _s(inst.get("label")) or None})
    for inst in loose:
        key = CR.slug(inst.get("sweep_kind"))
        state = instance_state(inst)
        st = inst.get("status") or {}
        out.append({"key": _s(inst.get("id")) or key,
                    "label": _s(inst.get("label")) or _s(inst.get("vendor_name")) or key,
                    "host": _s(inst.get("portal_url")) or None, "kind": None, "registered": False,
                    "applies": True, "why": "", "provenance": None,
                    "applies_to_carrier": [], "applies_to_pos": [],
                    "state": state, "connected": state in (STATE_CONNECTED, STATE_FAILING),
                    "enabled": bool(inst.get("enabled")),
                    "last_run_at": st.get("last_run_at") or None, "last_status": st.get("last_status") or None,
                    "instance_label": _s(inst.get("label")) or None})
    return out


def _visible(rows, declaration, caps, org_id, posture):
    """THE predicate, dereferenced (never a second intersection written here)."""
    from app.modules.commcalc import connector_registry as CR
    return CR.visible(rows, declaration, caps, org_id, posture)


def integration_summary(ints):
    """`manual_only` is counted SEPARATELY rather than folded into `pending`: a source whose reports arrive by hand
    is working as intended, and a board that called it pending would send a super admin hunting a sign-in that has
    nowhere to go. `pending` is what is genuinely waiting on somebody."""
    rows = [i for i in (ints or []) if i.get("applies") is not False]
    off = [i for i in (ints or []) if i.get("applies") is False]
    connected = len([i for i in rows if i.get("connected")])
    manual = len([i for i in rows if i.get("state") == STATE_MANUAL_ONLY])
    return {"offered": len(rows), "connected": connected, "manual_only": manual,
            "pending": len(rows) - connected - manual, "set_up_but_not_applicable": len(off)}


# ── one company's card ────────────────────────────────────────────────────────────────────────────────────────────
def tenant_card(tenant, declaration, documents, integrations_rows, notice=None):
    """One row of the board. `notice` is stated rather than left to the reader: a company with nothing declared, or
    with a declaration the platform has no documents for, is a REAL gap a super admin must close — never a green
    "0 of 0 documents", which is the plausible-looking zero CLAUDE.md warns about."""
    t = tenant or {}
    d = declaration or {}
    if notice is None:
        if not declared_anything(d):
            notice = NOTICE_NOTHING_DECLARED
        elif not documents:
            notice = NOTICE_NO_DOCUMENTS
    return {"org_id": t.get("org_id"), "name": _s(t.get("name")) or _s(t.get("org_id")),
            "vertical": t.get("vertical"), "is_active": t.get("is_active") is not False,
            "setup_done_at": t.get("documents_setup_done_at"),
            "declaration": {"carriers": list(d.get("carriers") or []), "pos": list(d.get("pos") or []),
                            "pos_declared": bool(d.get("pos_declared")), "reasons": list(d.get("reasons") or [])},
            "documents": list(documents or []), "document_summary": document_summary(documents),
            "integrations": list(integrations_rows or []),
            "integration_summary": integration_summary(integrations_rows),
            "notice": notice}
