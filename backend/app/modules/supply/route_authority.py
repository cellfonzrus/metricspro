"""ONE HOME — does a supply route ASK WHO IS CALLING?

Index §CORE-57.1. Written 2026-11-29 by the daily security pass (§CORE-42), whose rotation landed on
`supply` and found **four write routes that take no `authorization` parameter at all** — the third
module in three days with the same class (`storeops` §STOREOPS-07.8, `storevisit` §CORE-55). The
platform-wide cause is fixed in §CORE-57: the sweep is no longer opt-in. This file is the module's
own half of it.

THE ONE THAT MATTERS, and it is not a leak — it is an ACT.
`POST /vendors/{vendor_id}/catalog/read` opens a live browser session at the vendor's ordering
portal using the tenant's STORED vendor password (via commcalc `live_login_start`), or calls the
vendor's API with the tenant's stored credentials. It took no `authorization` parameter, so it could
not ask who was calling: any signed-in person in the tenant whom `rep_surface` does not confine — a
store manager, an assistant manager — could make the platform sign in at the vendor, repeatedly.
The cost is not another tenant's rows; it is the vendor rate-limiting or locking the company's
account (the cooldown logic in `live_login_start` exists because that happens) and a person the
company gated out of buying seeing the vendor's cost catalogue.

★ ITS OWN SIBLING ALREADY GATED. ★ `POST /orders/{po_id}/open-session` performs the SAME act — the
same `live_login` session on the same vendor login row — and asks `_require_buyer` first. One route
gated and its twin open is, in the house's words, the same defect wearing a hat.

THE GATE CHOSEN, and why this one. `catalog/read` is pressed from `/supply/vendors`, whose every
other button (create, update, save-login) already asks `_require_vendor_admin`. Dereferencing that
same gate therefore closes the hole and takes no button away from anybody who has it today —
★ NO LOCKOUT ★ is of equal weight to the leak. It inherits that gate's deliberate degrade-open on an
unresolved caller (RBAC off ⇒ the house org is never locked out of its own vendor list); whether an
act that spends the tenant's vendor credentials deserves the stricter never-degrade `_require_buyer`
instead is the owner's call and is stated in the PR rather than taken here.

THE REST ARE POLICY, EXCUSED BY NAME. Starring an item, setting a reorder quantity and optimising a
cart are what any signed-in person on the supply screens does; their own siblings `POST /favorites`
and `POST /cart/place` take `authorization` for ATTRIBUTION only and gate on nothing either. So
they are declared open with a reason instead of being gated on a guess — but the excuse map may only
shrink, and the lock refuses an excuse without a sentence behind it.

RULE TWO: no vendor, carrier or tenant is named here. The vocabulary below is supply's OWN gate
helpers; §CORE-55's required-argument rule means a module that has not stated its words gets no
answer rather than another module's.
"""
from __future__ import annotations

import os

from app.core import route_authority as _ra

# ── the vocabulary of ASKING ──────────────────────────────────────────────────────────────────────
# Each already exists and is already this module's answer for its question; no new rule, no copy.
AUTHORITY_GATES = (
    "_require_vendor_admin",   # supply/router — the vendor ROSTER + login gate (asset _require_po_admin)
    "_require_buyer",          # supply/router — acting at the vendor / recording a spend
    "_require_po_admin",       # asset/purchase_orders — the roster gate itself, where reached directly
    "_can_edit_setting",       # core/router — the settings-area rule both of the above dereference
    # DELEGATED ASKING. `PUT /vendors/{vendor_id}/login` writes the login through commcalc's OWN
    # `save_data_source`, which asks `_require_import_admin` before anything is stored (and keeps the
    # SSRF guard and the write-only password with it). Reusing that endpoint's gate instead of adding
    # a second one here is the one-home rule working as intended, so both names count as asking.
    "save_data_source",
    "_require_import_admin",
)

# A scheduler entrypoint carries a shared secret rather than a user token. That is asking too — of a
# different principal — so it counts as gated. None exist in supply today; the vocabulary is stated
# anyway so that adding one does not read as ungated.
SECRET_GATES = ("verify_notify_secret", "x_notify_secret", "x_cron_secret")

# ── writes excused BY NAME, because they act on NOBODY ─────────────────────────────────────────────
# A ratchet, never a licence. A write belongs here only when it changes no person's and no store's
# facts and spends nothing — and never when it acts at the vendor or records money.
EXCUSED_WRITES = {
    "POST /favorites/remove": "un-stars a catalogue item for the tenant; its sibling POST /favorites "
                              "gates on nothing either, and starring is what every supply user does",
    "POST /favorites/qty": "sets the reorder quantity on the tenant's own starred item; same audience "
                           "as POST /favorites",
    "POST /cart/optimize": "PURE COMPUTE — re-reads stored prices and returns a plan; writes nothing, "
                           "spends nothing, acts at no vendor",
    "POST /favorites": "stars a catalogue item for the tenant; takes `authorization` for ATTRIBUTION "
                       "only, which is not a gate, and the audience is every supply user",
    "POST /cart/place": "turns the cart into DRAFT purchase orders and nothing else — nothing is "
                        "placed at the vendor and no money moves until open-session / submit, which "
                        "both ask `_require_buyer`. REPORTED to the owner as declared-open rather "
                        "than gated on a guess: whether raising a draft PO should itself need the "
                        "buyer grant is a policy call, not mine",
}

# ── reads excused BY NAME, with a reason ──────────────────────────────────────────────────────────
# Each returns the tenant's own supply setup or catalogue, which every signed-in person in that
# tenant may legitimately see, and which `rep_surface` already withholds from a confined employee
# (hand-measured 2026-11-29 against production: 403 for a confined rep, 401 for a stranger).
EXCUSED_READS = {
    "GET /vendors": "the tenant's own vendor roster, drawn by every supply screen",
    "GET /vendors/{vendor_id}/catalog": "the catalogue already pulled for this tenant's vendor",
    "GET /vendors/{vendor_id}/customers": "the tenant's own store list as the vendor holds it",
    "GET /vendors/{vendor_id}/customers.csv": "the same rows as the read above, as a file",
    "GET /compare": "the tenant's price comparison, the module's main screen",
    "GET /orders": "the tenant's own supply orders",
    "GET /orders/{po_id}": "one of the tenant's own supply orders",
    "GET /summary": "counts for the tenant's supply dashboard",
}


def classify_routes() -> list[dict]:
    """Every supply route, with how (and whether) it asks who is calling. The AST walk lives in the
    one home (`app.core.route_authority`); there is no copy of it here."""
    return _ra.classify_routes(
        os.path.dirname(os.path.abspath(__file__)),
        gates=AUTHORITY_GATES,
        secret_gates=SECRET_GATES,
        skip_files=(os.path.basename(__file__),),
    )


def ungated_writes(rows=None) -> list[dict]:
    """Every WRITE route that asks nobody and is not excused above. Must be EMPTY."""
    return _ra.ungated_writes(rows if rows is not None else classify_routes(), EXCUSED_WRITES)


def ungated_reads(rows=None) -> list[dict]:
    """Every READ route that asks nobody and is not excused above. Must be EMPTY."""
    return _ra.ungated_reads(rows if rows is not None else classify_routes(), EXCUSED_READS)
