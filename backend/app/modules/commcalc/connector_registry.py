"""THE CONNECTOR REGISTRY — which connectors exist, and what POS / carrier each APPLIES TO. PURE core.

OWNER (2026-09-21, a Verizon tenant whose declared POS is RQ), verbatim, on the Inventory Values
page's chip "🔌 RQ portal connection / last: error / The b2bsoft (wsreports.b2bsoft.com) portal client
is not reverse-engineered yet …": *"it says rq connection but refers to b2b reports"*.

THE CLASS (CLAUDE.md "A fix is a DESIGN fix", measured before building). Connectors — portal sweeps
(`*_sweep_config`), data-source logins (`data_source.processor`), the mailbox / FTP pulls — carried
NO POS / carrier scope in any registry: `commcalc/upload`'s AUTO_SOURCES tile ids, `commcalc/
connectors`' sweep-kind picker, `connector_route_policy` (mig 998) and `_CONNECTOR_SLUG_SOURCE` all
key on the connector SLUG and presume the connector applies to every tenant. So the one portal-sweep
connector that exists (a b2bsoft one) was offered to a tenant that declared RQ, labelled with the
tenant's own POS term (#262's `usePosTerm`) over a vendor-specific form, and its stub error — which
spelled the vendor — reached the page as the connector's last status. The health scan, the control
box lamp and the login-popup attention providers judged it the same way.

Report kinds solved the SAME class in mig 1010: `applies_to_pos` / `applies_to_carrier` as data,
visible = applies ∩ declaration AND defined, ONE visibility function on every surface, a
build-failing lock. This module gives connectors that shape and REUSES that mechanism:

  · `commcalc.connector_registry` (mig 1014) — one row per connector per org, keyed on the slug the
    platform already dispatches on (data_source.processor / sweep_kind / connector_route_policy
    .connector / b2b_sweep_config.connector), with `aliases` for the second spelling the dispatchers
    accept, its `label` + `host` (what copy dereferences), `applies_to_pos[]` / `applies_to_carrier[]`
    codes ({} = any), `defined_by`. House rows = the platform default; a tenant row overrides per key
    (the mig-207 shape, through `report_kinds.merge_rows`).
  · `HOUSE_CONNECTORS` — the byte-equal CODE MIRROR of the 1014 seed (parsed back by
    `harness_connector_scope_lock.py`), so every surface answers honestly BEFORE the migration is
    applied and says `registry_ready:false`. The three merchant card portals mirror their label / host
    from `merchant_portals.PORTALS` — one home for those facts, never a copy.
  · THE DECLARATION is `report_kinds.tenant_declaration` — THE one reader; nothing here reads the
    pos_system term or the carrier rows itself.
  · THE PREDICATE is `report_kinds.visible_kinds` / `hidden_kinds`, called with the `connector:` cap
    namespace (`CAP_PREFIX`) — the super-admin widening rides the SAME ui_label_override 'cap' scope
    as `kind:<key>` / `carrier:` / `pos:`. Frontend twin: `lib/connectors.ts::useConnectors` over
    `carrier-scope.reportKindsVisible(rows, declaration, caps, 'connector:')`.
  · `scope(rows, declaration, slug)` — what EVERY connector surface asks: does this slug apply to this
    tenant, and what is it called. A slug the registry does not know is a tenant-defined connector and
    is NEVER withheld (`registered: False`, `applies: True`) — the registry hides only what it knows.
  · `neutral_line(pos, pos_declared)` — the ONE sentence a surface renders when no reports-portal
    connector is defined for the declared POS; the frontend twin carries the same words and the lock
    pins them equal.

RULE TWO. No POS, carrier or vendor name is DECIDED ON here: `HOUSE_CONNECTORS` carries them as DATA
(the seed's mirror, after the `HOUSE_CONNECTOR_KEYS` marker the vocabulary guard splits on), and every
caller passes a slug read off its own row. Copy in `b2b_sweep.py` / `vidapay_sweep.py` receives the
row's `label` / `host` and spells nothing.

NOT MONEY-TOUCHING. Nothing here reads or writes a rate, plan, payout or any calculation input; it
decides which connectors a tenant is SHOWN. Sweep dispatch is untouched (mig 998 owns the route gate).
"""
import datetime as _dt
from urllib.parse import urlparse

from app.modules.commcalc import report_kinds as _rk
from app.modules.commcalc import merchant_portals as _mp
# Each dispatchable connector KIND is spelled ONCE, by the module that owns it — the same dereference
# `router._SOURCE_SCRAPERS` makes. A literal here would be the second copy, and the two copies
# disagreeing is exactly how a feed ends up dispatchable with no door.
from app.modules.commcalc.pos_report_sweep import CONNECTOR as POS_REPORT_CONNECTOR
from app.modules.supply.portal import SUPPLY_PROCESSOR as SUPPLY_CONNECTOR
from app.modules.commcalc.supplier_invoice_sweep import CONNECTOR as SUPPLIER_INVOICE_CONNECTOR
from app.modules.commcalc.processor_backoffice_sweep import CONNECTOR as PROCESSOR_BACKOFFICE_CONNECTOR
from app.modules.commcalc.trade_in_return_sweep import CONNECTOR as TRADE_IN_RETURN_CONNECTOR

HOUSE_ORG = _rk.HOUSE_ORG
# THE SEED'S MIGRATIONS, in apply order. A LIST, not one file, and that is the point: a new house
# connector used to mean EDITING an already-applied migration, because the lock compared the mirror
# below against exactly one file. So the cheapest way to ship a feed was to leave it out of the
# registry entirely — which is what happened twice (see POS_REPORT / SUPPLY below). A later migration
# appends; `MIGRATION` stays as the first for the callers that name it.
MIGRATIONS = ("1014_connector_registry.sql", "1084_connector_registry_dispatchable_kinds.sql",
              "1099_connector_registry_supplier_invoice.sql",
              "1117_connector_registry_processor_backoffice.sql",
              "1150_connector_registry_trade_in_return.sql")
MIGRATION = MIGRATIONS[0]
TABLE = "connector_registry"
CAP_PREFIX = "connector:"                    # ui_label_override scope 'cap' namespace (beside kind:/carrier:/pos:)
KINDS = ("portal", "mailbox", "ftp", "google_sa")
_COLS = ("key", "aliases", "label", "host", "kind", "applies_to_pos", "applies_to_carrier", "defined_by",
         "sort_order", "is_active")
NEUTRAL_LABEL = "reports portal"
MISS_NOT_GRANTED = "not_granted"      # the axis `scope` reports when the TENANT'S GATE withheld it             # copy's fallback when no registry row names the connector


def _c(**kw):
    row = {"aliases": [], "host": None, "kind": "portal", "applies_to_pos": [], "applies_to_carrier": [],
           "defined_by": "house", "is_active": True, "notes": None}
    row.update(kw)
    return row


def _merchant(key, sort_order, notes):
    """A merchant card portal's row, its label + host READ from merchant_portals.PORTALS (one home)."""
    p = _mp.PORTALS[key]
    return _c(key=key, label=p["label"], host=urlparse(p["base_url"]).netloc, sort_order=sort_order, notes=notes)


# ── THE HOUSE SEED'S MIRROR (byte-equal to mig 1014 — the lock parses the SQL and compares) ───────
# Vendor names, hosts and POS / carrier CODES are DATA here; the vocabulary guard scans this module for
# a vendor spelling only BEFORE the HOUSE_CONNECTOR_KEYS marker below.
HOUSE_CONNECTORS = [
    _c(key="b2bsoft", aliases=["b2b"], label="B2B Soft wsreports", host="wsreports.b2bsoft.com",
       applies_to_pos=["b2bsoft"], sort_order=10,
       notes="The POS reports portal (daily Sales Transaction Details, Inventory Aging). Applies to the POS whose portal it is; its pull route is closed by mig 998."),
    _c(key="vidapay", aliases=["total_access"], label="VidaPay master-agent portal", host="www.vidapaycrm.com",
       applies_to_carrier=["total"], sort_order=20,
       notes="The master-agent (MA) portal family; total_access is the same portal under its other name."),
    _c(key="epay", label="ePay Owner Portal", host="ownerportal.epayworldwide.com", applies_to_carrier=["boost"], sort_order=30,
       notes="MI & ATU, comprehensive comp, payment detail — the same carrier scope its report kinds carry in mig 1010."),
    _c(key="dlar", label="Carrier KPI portal (DLAR)", host="boostelevatego.com", sort_order=40,
       notes="Store + rep KPI reports. Any-scope because its report kinds (dlar_rep / dlar_store) are any-scope; narrow it here, never in code."),
    _c(key="vip", label="Distributor portal", host="www.vipwireless.com", applies_to_carrier=["boost"], sort_order=50,
       notes="Distributor invoices, PayGo, asset ledger — the same carrier scope its report kinds carry in mig 1010."),
    _merchant("payanywhere", 60, "Merchant card portal (mig 955). Any tenant may run a standalone card terminal."),
    _merchant("transfirst", 70, "Merchant card portal (mig 955)."),
    _merchant("businesstrack", 80, "Merchant card portal (mig 955)."),
    _c(key="mailbox", aliases=["email_sweep"], label="Email-ingested reports (mailbox)", kind="mailbox", sort_order=100,
       notes="The IMAP attachment sweep. Any POS or vendor that emails report files."),
    _c(key="ftp", label="FTP / SFTP drop", kind="ftp", sort_order=110, notes="The FTP-pull sweep."),
    _c(key="google_closing", label="Daily-closing responses sheet", host="docs.google.com", kind="google_sa", sort_order=120,
       notes="The closing-form responses sheet (service account)."),
    # ── mig 1084 appends from here (owner report 2026-10-15) ──────────────────────────────────────
    # Owner, verbatim: *"as a new user how do i know where to integrate the teamportal to get the pos
    # data to compare to teh daily closing"*. He could not, and the answer was not a missing screen:
    # these two connector KINDS were dispatchable (`router._SOURCE_SCRAPERS`) and had no registry row,
    # so the processor picker did not offer them, the Connectors page had no card for them, and
    # `_connector_label` fell through to NEUTRAL_LABEL. The feed ran; nobody could reach it.
    #
    # NO HOST on either, deliberately, and not an omission: these are kinds, not vendors. The address
    # is a value on the tenant's own `data_source` row (RULE TWO), so a host here would be the one
    # vendor spelling this registry exists to keep out of code. `ftp` carries none for the same reason.
    # ANY scope for the same reason: any tenant may run a back-office reports portal or order from a
    # supply vendor, whatever POS or carrier they declared.
    _c(key=POS_REPORT_CONNECTOR, label="Back-office POS reports", sort_order=90,
       notes="A back-office POS reports portal — the daily report of what each worker sold, per declared category, for checking against what the reps declared at closing (index §COMMCALC-07). The address, the report list and the category mapping are declared per tenant on its own login row."),
    _c(key=SUPPLY_CONNECTOR, label="Supply vendor portal (ordering)", sort_order=140,
       notes="A supply vendor's own portal: the catalogue crawl and the draft order (index §36 / §51). Registered 2026-10-15 as the sibling of the POS-report kind — it had been dispatchable with no registry row since it shipped, so no tenant could pick it either."),
    # ── mig 1099 appends from here (owner ask 2026-10-27) ─────────────────────────────────────────
    # The first feed to ship AFTER the §I ratchet, and it shipped with its door in the same change:
    # the registry row and `router._SOURCE_SCRAPERS[supplier_invoice]` are one PR, not two. No host and
    # ANY scope for the reasons stated above — a kind, not a supplier, and any tenant may be invoiced.
    _c(key=SUPPLIER_INVOICE_CONNECTOR, label="Supplier invoices (billing portal)", sort_order=150,
       notes="A supplier's own portal publishing the invoices it has billed us, pulled so every charge can be checked against the sale that should have collected for it (index §COMMCALC-38). The address, the report list, the date filters and the column vocabulary are declared per tenant on its own login row. Supplier-neutral: the distributor-only invoice feed ('vip') is its sibling, and index §COMMCALC-38 states why they are not yet one."),
    # ── mig 1117 appends from here (owner ask 2026-11-10) ─────────────────────────────────────────
    # A processor's back office that issues ONE LOGIN PER STORE (index §COMMCALC-59). No host and ANY
    # scope for the reasons stated above: a kind, not a vendor, and any tenant may have a processor
    # that works this way. Its door and its dispatcher ship in one PR, as the §I ratchet requires.
    _c(key=PROCESSOR_BACKOFFICE_CONNECTOR, label="Payment processor back office (per-store logins)", sort_order=160,
       notes="A payment processor's back office that issues ONE LOGIN PER STORE, pulled per store for the processor reconciliation (index §COMMCALC-59). The address, the report list, each report's filters and landing target, the login's own store and the date its history starts are declared per tenant on its own login row. Sibling of the company-wide owner-portal kind ('epay'), which is one login for the whole tenant and a different report family."),
    # ── mig 1150 appends from here (owner ask 2026-12-07) ─────────────────────────────────────────
    # The DEVICE side of a trade-in (index §COMMCALC-108): which handsets a store still owes back and
    # by when. No host and ANY scope for the reasons stated above — a kind, not a vendor, and any
    # tenant that takes trade-ins owes the devices back, which is the 2026-10-30 every-tenant rule
    # applied at the scope rather than asserted in prose. Door and dispatcher in one PR (§I ratchet).
    _c(key=TRADE_IN_RETURN_CONNECTOR, label="Trade-in returns (device logistics portal)", sort_order=170,
       notes="A portal that publishes the traded-in handsets a store still has to send back, pulled so a rep sees the devices they owe and their deadline before it passes (index §COMMCALC-108). The address, the report list, the date filters and the column vocabulary are declared per tenant on its own login row. Device-side only: the money a trade-in earns is index §COMMCALC-01."),
]
HOUSE_CONNECTOR_KEYS = [r["key"] for r in HOUSE_CONNECTORS]


# ── rows ──────────────────────────────────────────────────────────────────────────────────────────
def slug(v):
    """A connector slug in its matching form — lower-case, trimmed (the route policy's normaliser)."""
    return str(v or "").strip().lower()


def normalise_row(row):
    """A registry row as the engine reads it — arrays as lists, codes squashed, defaults filled. The
    output carries exactly the fields `report_kinds.visible_kinds` reads (`key`, `is_active`,
    `applies_to_pos`, `applies_to_carrier`, `defined_by`) plus this registry's own."""
    out = _c()
    out.update({k: row.get(k) for k in _COLS if k in row})
    out["org_id"] = row.get("org_id") or HOUSE_ORG
    out["defined_by_org"] = row.get("defined_by_org")
    out["notes"] = row.get("notes")
    out["key"] = slug(out.get("key"))
    out["aliases"] = [slug(a) for a in _rk._list(out.get("aliases")) if slug(a)]
    out["label"] = _rk._s(out.get("label")) or out["key"]
    out["host"] = _rk._s(out.get("host")) or None
    out["kind"] = out.get("kind") if out.get("kind") in KINDS else "portal"
    out["applies_to_pos"] = [_rk.code(c) for c in _rk._list(out.get("applies_to_pos")) if _rk.code(c)]
    out["applies_to_carrier"] = [_rk.code(c) for c in _rk._list(out.get("applies_to_carrier")) if _rk.code(c)]
    out["is_active"] = out.get("is_active") is not False
    out["sort_order"] = int(out.get("sort_order") or 100)
    out["defined_by"] = out.get("defined_by") if out.get("defined_by") in _rk.DEFINED_BY else "house"
    return out


def merge_rows(rows, org_id):
    """House + this org's rows merged per key — `report_kinds.merge_rows`, this registry's normaliser."""
    return _rk.merge_rows(rows, org_id, normalise=normalise_row)


def house_mirror():
    return [dict(normalise_row({**r, "org_id": HOUSE_ORG}), _source="house") for r in HOUSE_CONNECTORS]


def resolve(rows, connector):
    """The registry row for a slug — by `key` or by any of its `aliases`; None when unregistered."""
    s = slug(connector)
    if not s:
        return None
    for r in rows or []:
        if r.get("key") == s or s in (r.get("aliases") or []):
            return r
    return None


# ── THE PREDICATE — report_kinds', called, not copied ─────────────────────────────────────────────
def visible(rows, declaration, caps=None, org_id=None, posture=None):
    """The connectors this tenant is shown, with provenance: `report_kinds.visible_kinds` over the
    merged rows with the `connector:` cap namespace. THE rule every connector surface dereferences.

    `posture` (mig 1119) is the tenant's own gating posture, passed STRAIGHT THROUGH to the shared
    predicate — the gate's truth table lives in `core/feature_gate` and is not re-derived here.
    `None` = `inherit` = exactly what this function answered before the gate existed."""
    return _rk.visible_kinds(rows, declaration, caps, org_id, None, cap_prefix=CAP_PREFIX,
                             posture=posture)


def hidden(rows, declaration, caps=None, posture=None):
    """The connectors withheld, and why — `report_kinds.hidden_kinds` with the `connector:` namespace."""
    return _rk.hidden_kinds(rows, declaration, caps, cap_prefix=CAP_PREFIX, posture=posture)


def scope(rows, declaration, connector, caps=None, org_id=None, posture=None):
    """WHAT EVERY CONNECTOR SURFACE ASKS about one slug: does it apply to this tenant, and what is it
    called. PURE.

    Returns {applies, registered, key, label, host, kind, why, provenance}:
      · unregistered slug → applies True, registered False: a tenant-defined connector (a processor
        typed by hand) is the tenant's own row and is never withheld by a registry that does not know it;
      · registered and visible → applies True with the row's provenance;
      · registered and not visible → applies False, `why` from `hidden` (the declaration it misses)."""
    row = resolve(rows, connector)
    if row is None:
        return {"applies": True, "registered": False, "key": slug(connector) or None, "label": None, "host": None,
                "kind": None, "why": "not in the connector registry — a tenant-defined connector is never withheld",
                "miss": None, "provenance": None}
    base = {"registered": True, "key": row["key"], "label": row["label"], "host": row.get("host"), "kind": row.get("kind")}
    for v in visible(rows, declaration, caps, org_id, posture):
        if v["key"] == row["key"]:
            return {**base, "applies": True, "why": "", "miss": None, "provenance": v.get("provenance")}
    why = next((h["why"] for h in hidden(rows, declaration, caps, posture) if h["key"] == row["key"]), "not visible")
    # WHICH axis the declaration misses — so a surface can pick the POS sentence (the neutral line) or
    # the carrier one without parsing `why`. 'override' = hidden by the super-admin cap.
    # each axis through THE predicate (report_kinds.applies) with the other axis blanked — no second
    # intersection is written here
    pos_miss = not _rk.applies({"applies_to_pos": row["applies_to_pos"], "applies_to_carrier": []}, declaration or {})
    car_miss = not _rk.applies({"applies_to_pos": [], "applies_to_carrier": row["applies_to_carrier"]}, declaration or {})
    # MISS_NOT_GRANTED = the TENANT is gated and this connector was never granted it; the declaration
    # had no part in it, so a surface must not print the POS sentence and send somebody off to fix a
    # declaration that was never the reason. Deliberately NOT spelled with the posture's own word:
    # this is an AXIS, not a posture, and one word meaning both is how the two drift apart.
    miss = ("both" if (pos_miss and car_miss)
            else ("pos" if pos_miss else ("carrier" if car_miss else "override")))
    if not (pos_miss or car_miss) and _gated_refusal(why):
        miss = MISS_NOT_GRANTED
    return {**base, "applies": False, "why": why, "miss": miss, "provenance": None}


def _gated_refusal(why):
    """Does this refusal come from the TENANT'S POSTURE rather than its declaration? Asked of the
    gate's own vocabulary, never by matching words spelled here."""
    try:
        from app.modules.core import feature_gate as _fg
    except Exception:
        return False
    return _rk._s(why) in (_fg.BASIS_GATED_DEFAULT, _fg.BASIS_DENY)


def label_of(row_or_scope, fallback=NEUTRAL_LABEL):
    """The name copy prints for a connector — the registry's label, else the neutral noun. Never a
    vendor spelled by the caller."""
    return _rk._s((row_or_scope or {}).get("label")) or fallback


def host_of(row_or_scope):
    return _rk._s((row_or_scope or {}).get("host")) or None


# ── THE NEUTRAL LINE — one sentence, one home (frontend twin: lib/connectors.ts neutralConnectorLine) ──
def neutral_line(pos, pos_declared, noun="reports-portal"):
    """What a surface says when NO connector of this kind is defined for the tenant's declared POS.
    `pos` is the tenant's POS term (report_labels.pos_term / usePosTerm) — never a vendor spelled here."""
    if pos_declared:
        return (f"No {noun} connection is defined for {pos} yet — when {pos} has a reports portal, it can be "
                f"added under Connectors.")
    return (f"No POS is declared for this tenant yet, so no {noun} connection is offered. Declare your POS in "
            f"the Implementation wizard and the connection defined for it will appear here.")


def not_applicable_copy(sc, pos, pos_declared):
    """The sentence a surface that drives ONE connector prints when the registry withholds it — the
    neutral line when the DECLARED POS is what it misses (the owner's case), else the carrier /
    override reason from the registry. Frontend twin: lib/connectors.ts connectorNotApplicableCopy."""
    if (sc or {}).get("miss") == MISS_NOT_GRANTED:
        # The tenant is gated and this connector was never granted. Say THAT: a declaration sentence
        # here sends somebody to change a POS term that had nothing to do with the refusal.
        return ("This connector is not switched on for this tenant. A platform super admin turns it on "
                "under Admin \u2192 Tenant Gates.")
    if (sc or {}).get("miss") in ("pos", "both"):
        return neutral_line(pos, pos_declared)
    why = _rk._s((sc or {}).get("why")) or "it is not offered to this tenant"
    return (f"This connector is not offered to this tenant — {why}. Widen its scope in the connector registry "
            f"if this tenant does use it.")


# ── OPERATING A LOGIN ROW THAT ALREADY EXISTS (§COMMCALC-101, owner report 2026-12-07) ─────────────
#
# THE CLASS. "Is this connector OFFERED to this tenant?" and "may this login row that ALREADY EXISTS
# be operated?" are DIFFERENT QUESTIONS, and the offer catalogue answers only the first. The offer
# catalogue governs what a tenant may ADD; a row that is already there — with a portal URL, a sealed
# credential and a saved session on it — is a portal login by construction, and whether its kind is
# currently offered for setup cannot un-make that.
#
# WHAT WENT WRONG. `commcalc/email-imports` drew its 🔴 Live login button only for a connector the
# registry SHOWS this tenant (`useConnectors().byKey(processor)` searches `visible` alone). NY
# LOGISTICS declares no POS and its carrier is not on any house row, so `visible` is EMPTY for it —
# all five of its existing logins lost the button, including one sitting on `needs_2fa`, which has no
# other way to be given a code. The operator was left with the blind 🔐 Log in, whose own refusal
# reads "Open the live login and pass the check once" (`vidapay_sweep._HUMAN_CHECK_BLOCKED`): an error
# naming a button the page had decided not to draw. Measured on production 2026-12-07: two presses of
# `/login/start`, none of `/live-login/start`.
#
# WHY THE KIND AND NOT `applies`. The BACKEND act has never asked the offer catalogue —
# `_live_login_start_body` takes any row with credentials, subject to `connector_route_policy` (mig
# 998), which is the declared answer to "may this route be attempted at all". So a surface that hides
# the button is refusing what the platform permits. The honest fact about a row is its connector's
# KIND, which every registry row carries whether or not it is offered — `scope()` returns it on a
# withheld row too, so no new read is introduced here.
LIVE_LOGIN_KINDS = ("portal",)
"""The connector kinds that are reached by SIGNING IN AT A WEB PAGE. A mailbox, an FTP drop and a
Google service account have no sign-in page, so no live login can be offered for one — that is the
only reason a row is refused the button, and it is a fact about the kind, never about the tenant."""


def login_code_offered(row, *, now, ttl_minutes):
    """Is there a sign-in ATTEMPT in flight that a 2FA code can be submitted against? → {offered, why}

    PURE — `now` and `ttl_minutes` are handed in, so this is provable without a clock or a database,
    and `ttl_minutes` is the ONE home for that window (`vidapay_sweep.PENDING_TTL_MINUTES`) read by
    the caller rather than copied here.

    WHY THIS EXISTS (owner, 2026-12-08 03:33): *"keeps asking for 2fa and whne i enter the
    authenticator code it does not tkae or move ahead"*. Measured in `core.access_log`: SIX
    `POST …/login/verify`, all **400**, and `pending_state` is NULL on the row — so every code he
    typed was answered *"No login in progress — click Log in again to request a new code."* His code
    was never wrong. The page had opened a code box for a login attempt that did not exist.

    THE CLASS, for the third time this week (§COMMCALC-101, §COMMCALC-106): ONE VALUE, TWO FACTS.
    `auth_status = 'needs_2fa'` means *"a human must sign in"*. It does NOT mean *"a code box will
    work here"* — that needs a pending attempt on the blind path, and after a scheduled or manual
    PULL discovers a dead session there is none. The two readings were the same `needs_2fa`, and the
    surface picked the one that cannot complete, while the pull's own message said to use the live
    login.

    AND WHY THE PAGE COULD NOT TELL: `pending_state` is in `router._SOURCE_SECRETS`, popped before a
    row reaches the browser — correctly, it is a session blob. So the fact was unreachable and the
    surface had to guess. This attaches the DERIVED answer instead, which is no new data about the
    row and nothing a browser did not already imply.
    """
    pending = row.get("pending_state") if isinstance(row, dict) else None
    if not str(pending or "").strip():
        return {"offered": False,
                "why": ("no sign-in is in progress on this login, so there is no code to submit — "
                        "open the live login and sign in there")}
    started = (row or {}).get("pending_started_at")
    if not str(started or "").strip():
        # The verify endpoint skips its own age check when the row carries no start time, so this
        # must agree with it: an attempt with no clock on it is in progress, not expired.
        return {"offered": True, "why": "a sign-in is in progress and is waiting for its code"}
    try:
        began = _dt.datetime.fromisoformat(str(started).replace("Z", "+00:00"))
    except Exception:
        return {"offered": True, "why": "a sign-in is in progress and is waiting for its code"}
    try:
        if began.tzinfo is None:
            began = began.replace(tzinfo=_dt.timezone.utc)
        age_min = (now - began).total_seconds() / 60.0
    except Exception:
        return {"offered": True, "why": "a sign-in is in progress and is waiting for its code"}
    if age_min > float(ttl_minutes):
        return {"offered": False,
                "why": ("the sign-in attempt this code belonged to has expired — start a new one "
                        "rather than typing another code")}
    return {"offered": True, "why": "a sign-in is in progress and is waiting for its code"}


def unattended_code_source(row, *, has_mailbox):
    """WHERE DOES AN UNATTENDED SIGN-IN'S SECOND-FACTOR CODE COME FROM? → {source, why}

    `source` is "authenticator" (this login's own stored TOTP secret), "mailbox" (the code the portal
    e-mails, read out of the tenant's ingestion mailbox) or None. `why` is a sentence for an operator.

    THE CLASS THIS CLOSES (§COMMCALC-112, owner 2026-12-08 "Set it up"). The step that re-signs in
    without a human had ONE answer baked into it — the IMAP mailbox — and its gate was `oob_enabled`,
    a flag that names THAT source. So a portal account enrolled in an AUTHENTICATOR APP, with a
    usable secret already stored on its own row, was refused an unattended login outright: the secret
    was reachable only through `/live-login/submit-totp`, which needs a human to open the live window
    first. Two legitimate sources for one fact, and the one that needs nobody was unreachable.

    THE AUTHENTICATOR IS PREFERRED where both exist: it is derived on the spot from a secret we were
    given, so it needs no mailbox, no network round trip and no polling window, and it cannot pick up
    a code the portal has already retired.

    NOT A 2FA BYPASS — see portal_totp's module docstring, which is the scope note for all of this.
    An SMS or e-mail code dispatched to a human is never read by this platform except out of the
    tenant's OWN mailbox, which they configured for exactly that, and no captcha is ever answered.

    PURE: reads the row and `has_mailbox` only. `has_mailbox` is the tenant's own fact and is a
    REQUIRED argument — a caller that has not asked the org must not be able to answer (the
    2026-10-30 rule). Fails CLOSED: anything it cannot read is "no source", said out loud.
    """
    row = row if isinstance(row, dict) else {}
    # WAS A SECOND FACTOR ASKED FOR AT ALL? Derived HERE, from the same two row facts the source is
    # derived from, and carried on every answer — so `unattended_signin_plan` can tell "no code
    # needed" from "a code was expected and none can be read" without a second copy of these tests.
    asked = bool(row.get("oob_enabled") or row.get("totp_secret") or row.get("has_totp"))
    secret_known = "totp_secret" in row
    secret = str(row.get("totp_secret") or "").strip()
    bad_secret = ""
    if secret:
        try:
            from app.modules.commcalc import portal_totp as _totp
            _totp.normalize_secret(secret)
            return {"asked": asked, "source": "authenticator",
                    "why": "this login's own authenticator secret answers the second factor"}
        except Exception as e:
            # NEVER quotes the secret — portal_totp.TotpError is written to be operator-safe.
            bad_secret = str(e) or "the stored authenticator secret cannot be read"
    elif not secret_known and row.get("has_totp"):
        # A SURFACE only ever sees `has_totp`: the secret itself is stripped before a row leaves the
        # API (router._SOURCE_SECRETS), so shape cannot be re-checked here. "Configured" is the most
        # that side can know, and it is the same answer the server reaches with the secret in hand.
        return {"asked": asked, "source": "authenticator",
                "why": "this login's own authenticator secret answers the second factor"}

    if row.get("oob_enabled"):
        if has_mailbox:
            why = "the portal e-mails its code, and the tenant's ingestion mailbox is where it is read"
            if bad_secret:
                why = ("%s So the code is read from the tenant's ingestion mailbox instead." %
                       bad_secret.rstrip() if bad_secret.rstrip().endswith(".")
                       else "%s. So the code is read from the tenant's ingestion mailbox instead."
                       % bad_secret.rstrip())
            return {"asked": asked, "source": "mailbox", "why": why}
        return {"asked": asked, "source": None,
                "why": ("unattended login is on for this login, but this organisation has no "
                        "ingestion mailbox configured (Data Imports \u2192 Email imports), so there "
                        "is nowhere to read the code from")}
    if bad_secret:
        return {"asked": asked, "source": None, "why": bad_secret}
    return {"asked": asked, "source": None,
            "why": ("this login has no unattended second factor: save its authenticator secret, or "
                    "turn on reading the code from the ingestion mailbox")}



def unattended_signin_plan(row, *, has_mailbox):
    """MAY AN UNATTENDED SIGN-IN BE TRIED AT ALL, and will it need a code? → {attempt, code_source, why}

    OWNER DIRECTIVE 2026-12-10, of a portal that simply has no second factor: *"cant we not do live
    login as tehre is no 2fa for this it is asimpole login"*. He was right, and the thing in the way
    was one guard.

    THE CLASS — ONE ABSENCE, TWO FACTS, the same shape as §CORE-17.3i and the three siblings in this
    family. "This login has no code source saved" was read as "this login cannot sign in", when for a
    portal that never challenges it means "no code is needed". `login_unattended` already returns the
    session when the portal does not challenge; nothing but the pre-flight refusal stood in front of
    it.

    WHY THIS IS NOT A THIRD VALUE OF `unattended_code_source`. That function answers *where does the
    CODE come from*, and `None` is the honest answer when there is no code to fetch — a surface that
    says "no second factor configured" is still right. Folding "may we try?" into it would make one
    value mean two things, which is the defect above wearing the fix's name. So this is a separate
    answer that DEREFERENCES it and holds no copy of its rules.

    THE RULE:
      · a code source exists → try, through that source;
      · NO code source and the operator never asked for one → TRY, with no code source. The portal
        may still challenge, and then a human is needed — which is exactly what the caller reports;
      · NO code source and the operator DID ask for one (the mailbox flag is on, or a secret is
        stored but unreadable) → DO NOT TRY. That login is misconfigured rather than second-factor
        free, and spending an attempt on it is the account-lockout risk the original guard existed to
        avoid. This half is deliberately not relaxed.

    PURE. `has_mailbox` is the tenant's own fact and a REQUIRED argument — a caller that has not
    asked the org must not be able to answer (the 2026-10-30 rule).
    """
    pick = unattended_code_source(row, has_mailbox=has_mailbox)
    src = pick.get("source")
    if src:
        return {"attempt": True, "code_source": src, "why": pick.get("why", "")}
    # DID THE OPERATOR ASK FOR A SECOND FACTOR? Read off the code-source answer, which states it:
    # re-deriving it here would be the second copy this split exists to avoid.
    if pick.get("asked"):
        return {"attempt": False, "code_source": None,
                "why": pick.get("why", "") or ("this login expects a second factor and no source for "
                                               "its code could be read")}
    return {"attempt": True, "code_source": None,
            "why": ("no second factor is configured for this login and none was asked for, so a "
                    "plain sign-in is tried; the portal may still challenge, and a human is needed "
                    "if it does")}


def live_login_offered(sc, portal_url=None):
    """THE one answer to "may this EXISTING login row be driven through the watchable live login?".

    `sc` is the row's own `connector_scope` (from `scope` / `scope_for`, already attached by
    `_strip_source_pw`) and `portal_url` is the row's address. Returns
    `{"offered": bool, "why": str}` — the `why` is the sentence a surface may show, so a refusal is
    never silent.

    THE RULE, in one place:
      · a REGISTERED connector whose kind signs in at a page → OFFERED, whatever the offer catalogue
        currently shows this tenant (that is the defect this function exists to end);
      · a REGISTERED connector of any other kind → refused, with the kind named;
      · NO registry answer (a tenant-defined connector, or a scope this could not be read) → the
        ROW'S OWN evidence decides: an address means a web login, and the registry's own stated
        principle is that a tenant-defined connector is never withheld.

    `applies` is deliberately NEVER consulted, which is also what makes this cross-tenant safe: one
    tenant's declaration cannot reach into another tenant's answer, because no declaration is read.
    Never raises — a shape this cannot inspect falls through to the address test."""
    kind = None
    if isinstance(sc, dict):
        kind = sc.get("kind")
    kind = (str(kind).strip().lower() if kind else "") or None
    if kind:
        if kind in LIVE_LOGIN_KINDS:
            return {"offered": True,
                    "why": "this login signs in at a web page, so it can be driven live"}
        return {"offered": False,
                "why": (f"a {kind} connector has no sign-in page, so there is nothing for a live "
                        f"browser to sign in to")}
    if str(portal_url or "").strip():
        return {"offered": True,
                "why": "this login has a web address of its own, so it can be driven live"}
    return {"offered": False,
            "why": ("this login has no web address and no registered connector, so there is no page "
                    "to sign in at — add its address on this row first")}


# ── WHICH CONNECTOR DOES A SAVED LOGIN ROW DISPATCH? (§COMMCALC-110, owner report 2026-12-08) ─────
#
# OWNER, verbatim, with the VidaPay sign-in URL pasted above it: *"should not be showing in cellfonz
# rus as it is boost"*.
#
# MEASURED FIRST, on production. Not a VidaPay bug and not a gating bug: `scope_of(client, <Cellfonz>,
# "vidapay")` already answers `applies False, miss "carrier"` — that tenant declares `boost` and the
# house `vidapay` row is scoped to `total`. The card showed because the `connector_instances` row the
# page renders carries `sweep_kind = "manual"`, the placeholder `POST /commcalc/connectors` defaults
# to, and the list asked the registry about THAT. `manual` names no connector, so `scope` took the
# "a tenant-defined connector is never withheld" branch and drew the card in full — 2FA badge, Run
# now, report form.
#
# THE CLASS. **A ROW'S DISPATCH KIND IS NOT ITS IDENTITY.** `sweep_kind` answers "which puller runs
# this when it is due", and for a hand-added login the honest answer to that is "none" — a different
# fact from "this is not any connector we know". So EVERY saved login on the placeholder kind escaped
# the POS / carrier scope it would otherwise be refused, whatever vendor's portal it pointed at. The
# fact needed to identify it was already in the payload every caller held: each registry row carries
# its own `host`, as DATA, from the mig-1014 seed.
#
# WHY THE ADDRESS AND NOT THE VENDOR NAME. `vendor_name` is free text a person typed (production holds
# both "Vida Pay" and "Viday Pay" for the same portal), so matching on it would be a name fold
# standing in for an identity — the class [[fold-key-as-authorization]] already forbids. The address is
# the fact the platform would actually sign in at.
#
# NO DECLARATION IS READ HERE, and that is what makes it cross-tenant safe by construction (the
# 2026-10-30 rule): identity is settled from the row and the registry before any declaration is
# consulted, so one tenant's declaration cannot reach another tenant's answer. Dispatch is UNTOUCHED —
# `router._sweep_registry()` still dispatches on `sweep_kind`, and a `manual` row still runs nothing.


def registered_host(value):
    """The comparable host of an address or a bare host — lower-cased, port dropped, `www.` dropped.
    Returns "" for anything this cannot read, which matches nothing."""
    s = str(value or "").strip()
    if not s:
        return ""
    host = urlparse(s if "//" in s else "//" + s).netloc or ""
    host = host.rsplit("@", 1)[-1].split(":", 1)[0].strip().lower().rstrip(".")
    return host[4:] if host.startswith("www.") else host


def host_is(registry_host, address):
    """Does `address` sit on `registry_host` — the host itself, or any subdomain of it? PURE.

    A registry row with NO host (a KIND rather than a vendor: a mailbox, an FTP drop, a back-office
    portal whose address each tenant declares) matches nothing, which is why those rows cannot claim
    a stranger's address. The suffix test carries its own dot, so `vidapaycrm.com.example.net` is not
    `vidapaycrm.com` — a look-alike host is a different host."""
    reg = registered_host(registry_host)
    got = registered_host(address)
    if not reg or not got:
        return False
    return got == reg or got.endswith("." + reg)


def instance_address(instance):
    """The web address a saved login row would be reached at — the one field that holds it."""
    return _rk._s((instance or {}).get("portal_url") if isinstance(instance, dict) else "") or ""


def instance_connector(rows, instance):
    """THE one answer to "which REGISTERED connector is this saved login row's?" → a registry row, or
    None when the registry knows of none. PURE; never raises.

    In order, and the order is the point:
      1. the row's DISPATCH KIND when the registry resolves it (key or alias) — the puller that will
         actually run is the operative fact, and it wins over a disagreeing address;
      2. else the row's OWN ADDRESS against the registry rows' `host` — the branch the placeholder
         kind falls into, and the defect this function exists to end;
      3. else None: a connector the registry does not know is the tenant's own and is never withheld
         (the registry hides only what it knows).

    No declaration, org, cap or posture is read."""
    if not isinstance(instance, dict):
        return None
    row = resolve(rows, instance.get("sweep_kind"))
    if row is not None:
        return row
    address = instance_address(instance)
    if not address:
        return None
    for r in sorted(rows or [], key=lambda r: (r.get("sort_order") or 100, r.get("key") or "")):
        if r.get("is_active") is not False and host_is(r.get("host"), address):
            return r
    return None


def instance_slug(rows, instance):
    """The slug to ask `scope` about for a saved login row — the registered connector it dispatches,
    else its own kind as written (so an unregistered row keeps naming itself)."""
    row = instance_connector(rows, instance)
    if row is not None:
        return row["key"]
    return slug((instance or {}).get("sweep_kind") if isinstance(instance, dict) else "")


def scope_for_instance(ctx, instance):
    """`scope` for a SAVED LOGIN ROW — what every surface that renders one asks. The answer carries
    `identified_by`: "kind" when the row's dispatch kind named the connector, "address" when the
    row's own address did, None when the registry knows of neither. A missing / broken context is
    INERT (applies True), as everywhere else here: a failed read must never hide a stored row."""
    if not isinstance(ctx, dict) or not ctx.get("rows"):
        out = scope_for(ctx, slug((instance or {}).get("sweep_kind") if isinstance(instance, dict) else ""))
        return {**out, "identified_by": None}
    rows = ctx["rows"]
    row = instance_connector(rows, instance)
    how = None
    if row is not None:
        how = "kind" if resolve(rows, (instance or {}).get("sweep_kind")) is not None else "address"
    sc = scope(rows, ctx.get("declaration") or {}, instance_slug(rows, instance), ctx.get("caps"),
               ctx.get("org_id"), ctx.get("posture"))
    return {**sc, "identified_by": how}


# ── payload ───────────────────────────────────────────────────────────────────────────────────────
def payload(rows, ready, declaration, caps, org_id, pos=None, pos_declared=False, posture=None):
    """The GET /commcalc/connector-registry body — everything a connector surface needs, computed ONCE."""
    vis = visible(rows, declaration, caps, org_id, posture)
    public = [{k: r.get(k) for k in _COLS + ("provenance", "provenance_text", "defined_by_org")} for r in vis]
    caps_conn = {k: v for k, v in (caps or {}).items() if str(k).startswith(CAP_PREFIX)}
    return {
        "registry_ready": ready, "migration": MIGRATION,
        "declaration": declaration,
        "connectors": public,
        "hidden": hidden(rows, declaration, caps, posture),
        # The tenant's gating posture, so a surface can say "gated" rather than "nothing applies" —
        # the gate's own word, never a boolean a page re-interprets.
        "posture": _posture_word(posture),
        "caps": caps_conn,
        "all_keys": [{"key": r["key"], "aliases": r["aliases"], "label": r["label"], "kind": r["kind"],
                      "applies_to_pos": r["applies_to_pos"], "applies_to_carrier": r["applies_to_carrier"]}
                     for r in rows if r["is_active"]],
        "pos": {"term": pos, "declared": bool(pos_declared)},
        "neutral_line": neutral_line(pos, pos_declared) if pos is not None else None,
    }


# ── LOADERS (org-scoped; house + this org only) ───────────────────────────────────────────────────
def load_registry(client, org_id):
    """(rows merged per key, ready) — house rows + this org's rows from mig 1014, else the mirror."""
    try:
        rows = (client.schema("commcalc").table(TABLE).select("*")
                .in_("org_id", sorted({HOUSE_ORG, str(org_id)})).execute().data) or []
        if not rows:
            return house_mirror(), False
        return merge_rows(rows, org_id), True
    except Exception:
        return house_mirror(), False


def load_caps(client, org_id):
    """This org's `connector:` cap overrides, in the `{cap_key: True/False}` form the predicate reads.
    DEREFERENCED, not read again: `core/feature_gate.load_grants` is the one reader of the grant rows
    (`ui_label_override` scope 'cap'), so a super admin's decision cannot mean one thing here and
    another on the gating dashboard. Degrades to {} — never to a refusal."""
    try:
        from app.modules.core import feature_gate as _fg
        grants = _fg.load_grants(client, org_id, _fg.KIND_CONNECTOR)
    except Exception:
        return {}
    return {CAP_PREFIX + k: v for k, v in grants.items()}


def _posture_word(posture):
    """The posture as the GATE names it (`inherit` for anything unknown) — dereferenced, not spelled,
    so a page reads the same word the backend decided on."""
    try:
        from app.modules.core import feature_gate as _fg
    except Exception:
        return None
    return _fg.posture(posture)


def scope_context(client, org_id):
    """EVERYTHING `scope` needs for one org, read ONCE — for an endpoint to hand down to providers on
    the attention context (never read inside a cheap provider: the house-default read is an
    inheritance read, `org_id IN (tenant, house)`, which the login-popup isolation pin forbids there).
    Returns {rows, ready, declaration, caps, org_id}; on any failure the mirror + an unknown
    declaration, which shows LESS (design §7), never more."""
    rows, ready = load_registry(client, org_id)
    try:
        decl = _rk.tenant_declaration(client, org_id)
    except Exception:
        decl = {"pos": [], "carriers": [], "reasons": ["declaration could not be read"]}
    return {"rows": rows, "ready": ready, "declaration": decl, "caps": load_caps(client, org_id),
            "org_id": str(org_id), "posture": load_posture(client, org_id)}


def load_posture(client, org_id):
    """This tenant's gating posture — READ from `core/feature_gate`, the one home for that column.
    A copy of the read here is the second copy CLAUDE.md forbids."""
    try:
        from app.modules.core import feature_gate as _fg
        return _fg.load_posture(client, org_id)
    except Exception:
        return None


def scope_for(ctx, connector):
    """`scope` over a context from `scope_context`. A missing / broken context is INERT: applies True."""
    if not isinstance(ctx, dict) or not ctx.get("rows"):
        return {"applies": True, "registered": False, "key": slug(connector) or None, "label": None, "host": None,
                "kind": None, "why": "no connector-scope context", "miss": None, "provenance": None}
    return scope(ctx["rows"], ctx.get("declaration") or {}, connector, ctx.get("caps"), ctx.get("org_id"),
                 ctx.get("posture"))


def scope_of(client, org_id, connector):
    """One-call form for a single-slug call site (a public sweep config, a stub's error message)."""
    return scope_for(scope_context(client, org_id), connector)
