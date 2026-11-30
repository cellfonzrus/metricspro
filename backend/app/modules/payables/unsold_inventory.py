"""ONE home for "which devices are still unsold, and what is each one's purchase date, cost and
due date" — resolved per carrier from the config spine, never assumed.

OWNER REPORT 2026-10-22, verbatim: *"under Luxelink it is using Boost - it should not"* and *"there
is no data appearing for the phones which were purchased as per handset ordering and not sold ... to
be apparing in the aging, the aging report should show whatever is not sold after purchasing with how
many days they have been on the inventory"*.

THE CLASS. Inventory Aging read `commcalc.asset_ledger` and nothing else — the Boost/VIP consignment
snapshot — and Upcoming Invoice Payment Due read `commcalc.vip_invoices`. Both are one carrier's
plumbing, and a tenant on a different carrier therefore saw a card explaining that the program "does
not apply to your account". MEASURED 2026-10-22: Luxelink has **0** `asset_ledger` rows and **0**
`vip_invoices` — and **4,288** rows in `commcalc.device_payable_ledger`, with real IMEIs, carrying
exactly the facts the aging report needs. The empty screens were not missing data. They were the
wrong question.

WHY THIS IS NOT A THIRD SOURCE. `device_payable_ledger` (mig 095) is already the carrier-AGNOSTIC
per-IMEI materialization this module builds from every carrier's `payable_source_map` — IMEI, store,
model, invoice date, due date, sold flag, owed. Building another unsold-device derivation beside it
is the duplicate defect the house rules forbid, so this module READS it and shapes it into the
response the aging report already returns. Which feed answers is a DECLARED column
(`payable_source_map.unsold_source`, mig 1091): `source_table` keeps Boost on its own snapshot
byte-for-byte, `payable_ledger` is for a carrier that has no snapshot of its own.

THE WINDOW AND THE VERDICT ARE NOT DECIDED HERE either — they are `device_aging_policy`'s
(§COMMCALC-26), so a 12-day carrier and a 60-day carrier are one comparison with two declared
numbers, and "unsold and payable = out of pocket" means the same thing on every screen that shows it.
"""
from app.modules.commcalc import device_aging_policy as _aging
from app.modules.payables import ledger_status as _ls
from app.modules.payables import recovered_amount as _rec

PAGE = 1000

SOURCE_TABLE = "source_table"
SOURCE_LEDGER = "payable_ledger"

#: THE FIELD THIS MODULE STAMPS ITS ANSWER INTO, named once so a reader of a shaped row does not
#: carry a second copy of the key. `asset/device_asset_drilldown` dereferences it to decide WHICH
#: relation each aging row was read out of (§CORE-17.3y) — a literal there would be the copied fact
#: the house rules forbid, and it would silently stop matching the day this key changed.
SOURCE_FIELD = "_source"


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# WHICH OF THESE MAPS ARE THIS TENANT'S OWN CARRIERS (owner report 2026-11-29)
# ══════════════════════════════════════════════════════════════════════════════════════════════════
#
# OWNER REPORT, verbatim: *"i ran performance overview and it showed me total in boost tenat"* —
# and *"this needs to be fixed here and everywhere"*.
#
# THE CLASS, not the instance. `commcalc.payable_source_map` was being read as the answer to
# "which carriers does this tenant have". It is not that fact. It is the tenant's PAYMENT-SOURCE
# configuration — where each carrier's devices, prices and sold-status are read from — and mig 095
# SEEDED one row per carrier that existed at the time. A carrier row that is later replaced leaves
# its map behind, and the map goes on answering a question it was never the record of.
#
# MEASURED LIVE 2026-11-29. The house org holds exactly ONE carrier row, and TWO active maps; the
# second names a carrier id that exists in no carrier row of any org. That one stale row was being
# shown as a carrier on three surfaces at once:
#   · the weekly review pack's "Inventory aging by carrier" table — the row the owner reported;
#   · the aging report's own window banner, which prints the SHORTEST declared window and was
#     therefore telling a 60-day tenant to sell within 12 days, and calling its windows "mixed";
#   · the billing-cadence read at `asset/router`, which resolves the cadence from `maps[0]` — i.e.
#     from whichever row the database returned first.
#
# ONE FACT, ONE HOME, DEREFERENCED. "Which carriers has this tenant declared" is already owned by
# `commcalc.carrier` and folded by `report_labels.normalize_carrier_code` (the same fold
# `report_kinds.tenant_declaration` uses to gate report kinds and connectors). This gate READS that
# fold; it does not keep a second copy of it, and it holds no carrier's words of its own.
#
# NOTHING DECLARED MEANS NOTHING IDENTIFIED (project rule 2026-10-30). A tenant with no carrier row
# identifies no map. Keeping the maps "because they are all we have" would be one tenant's
# vocabulary answering for a tenant that never said it, which is exactly the class that rule names.

MATCH_CARRIER_ID = "carrier_id"          # the map names a carrier row this tenant still has
MATCH_DECLARED_LABEL = "declared_label"  # the id is an orphan, but the map's own words are declared

#: Why a map was not treated as this tenant's. Words, in one place, so every surface says the same.
DROP_NOT_DECLARED = ("this company does not declare that carrier, so its payment settings are not "
                     "read and its devices are not aged under it")
DROP_NOTHING_DECLARED = ("this company has not declared a carrier yet, so no payment settings can "
                         "be attributed to one")
#: AND THE THIRD REASON, which is NOT a statement about the configuration. A read that FAILED used to
#: arrive here as an empty carrier list and so was reported as "nothing declared" — the screen then
#: told an administrator to go and add a carrier they had already added. An unreadable feed is not an
#: empty one, and a transient failure must never be described as the tenant's own setup gap.
DROP_UNREADABLE = ("this company's carriers could not be read just now, so no payment settings can "
                   "be attributed to one. Nothing has changed — try again in a moment")


def _carrier_code(value):
    """The tenant-vocabulary fold, dereferenced from the home that owns it. Imported at call time so
    this module keeps no import-time dependency on the reporting side."""
    from app.modules.commcalc import report_labels as _rl
    return _rl.normalize_carrier_code(value)


def maps_declared(maps, carrier_rows, *, declaration_read=True):
    """PURE. The subset of `maps` that belongs to the carriers THIS tenant declares, and why.

    `carrier_rows` is the org's own `commcalc.carrier` rows — a REQUIRED argument, never a default
    with a house carrier behind it. A caller that has not asked the org must not be able to answer.

    `declaration_read` is the caller saying whether it actually GOT an answer. False means the read
    failed, which is not the same fact as an empty declaration and must not be described as one: the
    reason becomes `DROP_UNREADABLE` and `declaration_unreadable` says so. It is a house default
    (a switch, not a tenant's vocabulary), so every existing caller reads exactly as before.

    A map belongs when it names a carrier row the tenant still has (`carrier_id`), else when its own
    label folds to a code the tenant declared — which is how a map orphaned by a replaced carrier
    row keeps its devices instead of dropping them onto the unnamed row. Nothing declared keeps
    nothing.

    Returns {maps, dropped, declared, matched_by, nothing_declared, declaration_unreadable} — the
    dropped rows carry a `reason` in words, so a surface can state the absence rather than silently
    showing one row less.
    """
    rows = [r for r in (carrier_rows or []) if r]
    ids = {str(r.get("id")) for r in rows if r.get("id")}
    declared = sorted({c for c in (_carrier_code(r.get("code") or r.get("name")) for r in rows) if c})
    # WHY A MAP WAS NOT THIS TENANT'S, in the three shapes that are three different facts.
    if not declaration_read:
        no_answer = DROP_UNREADABLE
    elif not declared:
        no_answer = DROP_NOTHING_DECLARED
    else:
        no_answer = DROP_NOT_DECLARED
    kept, dropped, matched = [], [], {}
    for i, m in enumerate(maps or []):
        cid = str((m or {}).get("carrier_id") or "")
        # KEYED ON THE MAP, not on its carrier id: two maps orphaned of their carrier both carry a
        # blank id and collided on one entry, so a second rescued row had no verdict of its own.
        key = cid or f"{(m or {}).get('id') or ''}#{i}"
        if cid and cid in ids:
            kept.append(m)
            matched[key] = MATCH_CARRIER_ID
            continue
        if declared and _carrier_code((m or {}).get("label")) in declared:
            kept.append(m)
            matched[key] = MATCH_DECLARED_LABEL
            continue
        dropped.append({"carrier_id": cid or None, "label": (m or {}).get("label"),
                        "reason": no_answer})
    return {"maps": kept, "dropped": dropped, "declared": declared, "matched_by": matched,
            # "nobody declared anything" and "we could not ask" are two facts, and a surface that
            # cannot tell them apart blames the tenant for a failed read.
            "nothing_declared": bool(declaration_read and not declared),
            "declaration_unreadable": not declaration_read}


def policies_from(maps):
    """PURE. {carrier_id: resolved policy} for maps that are already this tenant's. The window's
    edges are the carrier's contract, resolved by the one home that owns them."""
    return {m.get("carrier_id"): _aging.resolve_policy(m) for m in (maps or [])}


def load_carrier_gate(client, org_id):
    """THE one reader of `payable_source_map` for policy, gated by the tenant's own declaration.

    Every caller goes through here (directly, or through `load_policies` below), so no surface can
    forget to dereference the declaration — which is the only way this fix cannot un-wire.
    Fail-soft: an unreadable config identifies nothing and says so, rather than widening.
    """
    try:
        maps = (client.schema("commcalc").table("payable_source_map").select("*")
                .eq("org_id", org_id).eq("is_active", True).limit(200).execute().data) or []
    except Exception as e:
        print(f"WARN payables load_carrier_gate: source maps unreadable (house default applies): {e}")
        maps = []
    carrier_rows, read = [], True
    try:
        carrier_rows = (client.schema("commcalc").table("carrier").select("id,name,code,is_default")
                        .eq("org_id", org_id).limit(200).execute().data) or []
    except Exception as e:
        # THE FAILURE IS CARRIED, not flattened into "they declared nothing". Both answers identify
        # no map — the safe direction — but only one of them is true, and the other one accuses the
        # tenant of a setup gap they do not have.
        print(f"WARN payables load_carrier_gate: carrier rows unreadable (nothing identified): {e}")
        read = False
    return maps_declared(maps, carrier_rows, declaration_read=read)


def load_policies(client, org_id):
    """{carrier_id: resolved policy} for the org, plus the maps themselves.

    Returns (policies, maps) — the maps GATED by the tenant's own carrier declaration (see the
    section above). Fail-soft: an unreadable config yields ({}, []) and every caller then uses the
    house default, which is what the platform showed before any of this was declarable. Callers that
    need to explain an absence read `load_carrier_gate` instead and keep its `dropped` rows.
    """
    gate = load_carrier_gate(client, org_id)
    return policies_from(gate["maps"]), gate["maps"]


def policy_for(policies, carrier_id):
    """The policy for a row's carrier, or the house default. A row whose carrier has no map is never
    refused — it is simply held to the default window, and `declared` says so."""
    return policies.get(carrier_id) or _aging.resolve_policy()


def ledger_sourced_maps(maps):
    """The maps that declare the per-IMEI ledger as their unsold-device source."""
    return [m for m in maps or []
            if str(m.get("unsold_source") or SOURCE_TABLE).strip().lower() == SOURCE_LEDGER]


def fetch_unsold_from_ledger(client, org_id, carrier_ids=(), date_from="", date_to=""):
    """Unsold devices out of `device_payable_ledger`, shaped like an `asset_ledger` aging row.

    The shape is deliberate, not incidental: the aging report's response, its export columns and its
    frontend all speak `acquired_date` / `owed_to_vip` / `date_sold`, so presenting the ledger in that
    vocabulary means ONE report renders both carriers instead of a parallel screen for the second one.
    `acquired_date` is the ledger's `invoice_date` — for a Total device that is the activation/order
    date the handset ordering sheet dates, which is what "how many days has it been on inventory"
    counts from.

    `sold_flag` is the ledger's own, built from each carrier's declared sold source; a row the build
    could not judge is NOT treated as unsold, because claiming a sold handset is still on the shelf
    invents an exposure. `date_from`/`date_to` narrow by invoice date through the one window home.
    """
    from app.modules.commcalc import date_window as _dw
    from app.modules.core import feed_read as _feed_read

    def _make():
        # A FRESH builder per page (postgrest builders carry their last range), and the paging
        # order is applied by the one home — an unordered paged read serves some rows twice and
        # others never (§19.48 / core/feed_read.py).
        # A line that bought no device is not unsold INVENTORY — there is no device to hold, so it
        # can never age and can never be paid out of pocket (§COMMCALC-32). Excluded through the one
        # home, the same filter the payables list makes.
        q = _ls.exclude_non_payable(
            client.schema("commcalc").table("device_payable_ledger")
            .select("imei,store,device_model,carrier_id,owed,net_owed,invoice_date,due_date,"
                    "sold_flag,sold_date,status,owed_source,due_source")
            .eq("org_id", org_id).eq("sold_flag", False))
        if carrier_ids:
            q = q.in_("carrier_id", list(carrier_ids))
        if date_from or date_to:
            q = _dw.apply_window(q, "invoice_date",
                                 _dw.resolve_window(date_from, date_to, 0))
        return q

    out = []
    for r in _feed_read.read_all(_make):
        out.append({
            "esn_imei": r.get("imei"),
            "store": r.get("store"),
            "device_model": r.get("device_model"),
            "carrier_id": r.get("carrier_id"),
            "category": "On Inventory",        # the vocabulary the report filters on
            "status": r.get("status"),
            "acquired_date": r.get("invoice_date"),
            "due_date": r.get("due_date"),
            "date_sold": r.get("sold_date"),
            "owed_to_vip": r.get("owed"),
            "selling_price": None,
            "reimbursement": None,
            # PROVENANCE, carried so the screen can say where each figure came from instead of
            # implying it came from a consignment ledger this tenant does not have.
            SOURCE_FIELD: SOURCE_LEDGER,
            "_owed_source": r.get("owed_source"),
            "_due_source": r.get("due_source"),
        })
    return out


def stamp_aging(rows, policies, today=None):
    """Stamp `days_held`, `aging_bucket`, `out_of_pocket`, `days_overdue` and the verdict's BASIS on
    rows that already carry `acquired_date` / `due_date` / a sold signal.

    THE UNIVERSAL HIGHLIGHT (owner 2026-10-22: *"if the imei is not sold then the device has to be
    paid out of pocket whch needs to be highlighted universally"*). Every surface that shows a device
    calls this, so the flag cannot mean one thing on the aging report and another on payables. The
    verdict itself is `device_aging_policy.out_of_pocket` — `None` where neither a due date nor a
    holding period exists, which a screen must render as unknown rather than as settled.

    Returns a summary {devices, out_of_pocket, out_of_pocket_amount, not_measured,
    out_of_pocket_unpriced, amount_incomplete} so a caller can headline the exposure without
    re-walking the rows.

    WHY THE AMOUNT CARRIES ITS OWN HONESTY FLAG (§COMMCALC-29). A device can be out of pocket and
    carry no cost, and the sum then understates the exposure while LOOKING like a total. On
    2026-10-23 that was the whole of it: a mis-declared cost source priced nothing, so a real
    $595,125.59 of exposure headlined as $0.00 with no hint that the number was incomplete.
    `out_of_pocket_unpriced` counts the flagged devices with no amount, and `amount_incomplete` is
    the one boolean a screen reads before presenting the sum as a total.
    """
    n_oop, amt, n_unknown, n_unpriced = 0, 0.0, 0, 0
    recovered, n_netted, n_unmeasured, unmeasured_amt = 0.0, 0, 0, 0.0
    for r in rows or []:
        pol = policy_for(policies, r.get("carrier_id"))
        held = _aging.days_held(r.get("acquired_date"), today)
        sold = bool(r.get("date_sold")) or bool(r.get("sold_flag"))
        v = _aging.out_of_pocket(sold=sold, due_date=r.get("due_date"), days_held=held,
                                 policy=pol, today=today)
        r["days_held"] = held
        r["days_aged"] = held                  # the aging report's existing field name, kept
        r["aging_bucket"] = _aging.bucket(held, pol)
        r["sell_within_days"] = pol["sell_within_days"]
        r["window_declared"] = pol["declared"]
        r["out_of_pocket"] = v["out_of_pocket"]
        r["out_of_pocket_basis"] = v["basis"]
        r["days_overdue"] = v["days_overdue"]
        if v["out_of_pocket"] is None:
            n_unknown += 1
        elif v["out_of_pocket"]:
            n_oop += 1
            try:
                one = float(r.get("owed_to_vip") or r.get("owed") or 0)
            except (TypeError, ValueError):
                one = 0.0
            # WHAT THE CARRIER ALREADY RECOVERED COMES OFF THE BILL (§COMMCALC-33). Owner, 2026-10-26:
            # "the payments for all phones automatically are done from commission and rebates
            # received and auto adjusted". This summed the GROSS cost, so on Luxelink it headlined
            # $544,447.78 of "your own cash" against about $38,374 genuinely unrecovered. The
            # recovery and its basis are the ledger row's, read through the one home — never
            # re-derived here, and never assumed to be zero because a column was blank.
            net = _rec.out_of_pocket(one, r.get("rebate_amount"), r.get("rebate_basis"))
            r["recovered_amount"] = net["recovered"]
            r["recovered_basis"] = net["basis"]
            r["recovered_measured"] = net["measured"]
            r["recovery_netted"] = net["netted"]
            if net["measured"]:
                recovered += net["recovered"] or 0.0
                if net["covered"]:
                    n_netted += 1
            else:
                # The liability stays in the figure at its GROSS and is FLAGGED. Dropping it would
                # be the same defect in the other direction — and the Boost/VIP rows carry no
                # recovery basis at all, so dropping them would zero a real exposure.
                n_unmeasured += 1
                unmeasured_amt += one
            one = net["amount"] if net["amount"] is not None else one
            amt += one
            if not one and not net["covered"]:
                n_unpriced += 1
    return {"devices": len(rows or []), "out_of_pocket": n_oop,
            "out_of_pocket_amount": round(amt, 2), "not_measured": n_unknown,
            "out_of_pocket_unpriced": n_unpriced,
            # The netting, said out loud rather than silently subtracted: how much the carrier has
            # already taken back, how many devices that settles outright, and how much nobody
            # measured — which is NOT in `out_of_pocket_amount` and must be shown beside it.
            "recovered_amount": round(recovered, 2), "netted_devices": n_netted,
            "recovery_unmeasured": n_unmeasured,
            "recovery_unmeasured_amount": round(unmeasured_amt, 2),
            # The figure is not netted where this is set: the sentence has one home.
            "recovery_note": (_rec.UNMEASURED_NOTE if n_unmeasured else None),
            # TWO flags, because they are two different doubts and one boolean cannot carry both.
            # `amount_incomplete` keeps its original meaning exactly — flagged devices with NO price,
            # the §COMMCALC-29 defect — and `amount_not_netted` is the new one: the figure has not
            # been reduced by what the carrier already recovered, because nothing measured it.
            # Overloading the first would have quietly changed what every existing reader of it
            # believes, and two of its proofs caught that when I tried.
            "amount_not_netted": bool(n_unmeasured),
            "amount_incomplete": bool(n_unpriced)}


# ══════════════════════════════════════════════════════════════════════════════════════════════════
# AGING, PER CARRIER, OVER THE WHOLE SHELF (owner report 2026-11-17)
# ══════════════════════════════════════════════════════════════════════════════════════════════════
#
# OWNER REPORT, verbatim: *"the inventory aging is not correct it shows all devices out of the
# [carrier]'s day window"*. He was reading the Weekly Performance Review, and he was right.
#
# THE CLASS, not the instance. `/asset/aging` publishes TWO populations and they answer two
# different questions: `age_buckets` is EVERY unsold device aged, and `buckets` is the owed > 0
# subset — a BILLING-exposure read, which on the house org is almost entirely old stock because a
# device that has been paid for carries no `owed_to_vip`. A caller that composes the exposure subset
# and presents it as the shelf reports every device as past the window. Measured live 2026-11-17,
# house org: the shelf is 708 inside the window, 245 nearing it, 811 past it — and the subset the
# review quoted was 811 past it and nothing else.
#
# So the per-carrier fold lives HERE, once, over the population the caller hands in, and both the
# aging report and anything that quotes it read the same cells. A second fold beside this one is the
# duplicate defect the house rules forbid, and it would drift within the month.
#
# WHICH CARRIER A DEVICE BELONGS TO IS DECLARED, NEVER GUESSED. A ledger-sourced row carries
# `carrier_id`. A row out of a carrier's own snapshot does not carry one at all — its carrier is the
# map that DECLARED that snapshot as its unsold source, and that is an answer only while exactly one
# map declares it. Where it is not certain the devices get a row of their own, named, instead of
# being handed to whichever carrier happens to be first.


ATTRIBUTION_DECLARED = "declared"      # the row named its carrier
ATTRIBUTION_SOURCE = "source"          # the only carrier declaring this feed as its unsold source
ATTRIBUTION_UNCERTAIN = "uncertain"    # more than one carrier, or none, declares that feed
ATTRIBUTION_NONE = "unattributed"      # nothing in the row or the config answers

#: What a cell's label says when no carrier could be named. Words, in one place, so the report and
#: anything quoting it cannot describe the same devices two ways.
LABEL_UNCERTAIN = "Devices whose carrier is not declared"


def source_table_maps(maps):
    """The maps that keep their own consignment snapshot as their unsold-device source — the twin of
    `ledger_sourced_maps`, so neither direction is a literal at a call site."""
    return [m for m in maps or []
            if str(m.get("unsold_source") or SOURCE_TABLE).strip().lower() == SOURCE_TABLE]


def carrier_of_row(row, maps):
    """(carrier_id, attribution) for ONE unsold-device row. PURE.

    `attribution` says HOW the answer was reached, so a surface can state it rather than implying
    the carrier was recorded on the device. A snapshot row is attributed only when exactly one
    carrier declares that snapshot; two carriers on one feed is a real ambiguity and is reported as
    one, never resolved by picking.
    """
    cid = (row or {}).get("carrier_id")
    if cid:
        return cid, ATTRIBUTION_DECLARED
    src = str((row or {}).get(SOURCE_FIELD) or SOURCE_TABLE).strip().lower()
    owners = (ledger_sourced_maps(maps) if src == SOURCE_LEDGER else source_table_maps(maps))
    owners = [m for m in owners if m.get("carrier_id")]
    if len(owners) == 1:
        return owners[0].get("carrier_id"), ATTRIBUTION_SOURCE
    return None, (ATTRIBUTION_UNCERTAIN if owners else ATTRIBUTION_NONE)


def aging_by_carrier(rows, policies, maps, *, today=None):
    """Every handed-in unsold device, folded PER CARRIER against THAT carrier's own declared window.

    PURE. The rows must already be stamped by `stamp_aging` — this never re-buckets a device,
    because the window's edges are the carrier's contract and that comparison has one home
    (`device_aging_policy.bucket`). Pass the WHOLE shelf, not the owed > 0 subset: see the note at
    the top of this section for what happens when a caller passes the subset.

    Returns one cell per carrier that either declared a map or owns a device, each carrying its
    bucket counts, its devices, what is owed on it, and `attribution` — how its devices were
    attributed. A carrier with a map and no devices is still reported, so "nothing on the shelf" and
    "we never asked" cannot read the same.
    """
    def _cell(cid, label, policy, attribution):
        return {"carrier_id": cid, "label": label,
                "sell_within_days": policy["sell_within_days"],
                "warn_after_days": policy["warn_after_days"],
                "declared": bool(policy["declared"]),
                "attribution": attribution,
                # DEVICES INSIDE THE WINDOW, counted HERE and nowhere else. Every surface that
                # shows this table used to add `under45 + warn` itself — the screen, the
                # spreadsheet and the prose each with its own copy — and the deck, having no copy,
                # simply left the column out, so its rows rendered one cell short of their own
                # headings and every number after Devices slid one column left (owner report
                # 2026-11-29). The count is a property of the cell.
                "within_window": 0,
                "devices": 0, "owed": 0.0, "owed_missed": 0.0,
                _aging.BUCKET_FRESH: 0, _aging.BUCKET_WARN: 0, _aging.BUCKET_MISSED: 0,
                _aging.BUCKET_UNKNOWN: 0}

    cells = {}
    for m in (maps or []):
        cid = m.get("carrier_id")
        if not cid:
            continue
        cells[cid] = _cell(cid, m.get("label") or "(unnamed carrier)", policy_for(policies, cid),
                           ATTRIBUTION_DECLARED)
    uncertain = 0
    for r in rows or []:
        cid, how = carrier_of_row(r, maps)
        # COUNTED PER DEVICE, not per cell. This used to sit inside the `cid not in cells` branch
        # below, so it incremented once — the first time an unattributed device appeared — and
        # `devices_with_no_carrier` was therefore 1 however many there were. The prose that quotes
        # it says "N devices could not be attributed to a carrier", so the under-count read as a
        # single stray row rather than the whole shelf. Latent until a tenant declared no carrier
        # (found by the §COMMCALC-26.6 regression, 2026-11-29).
        if cid is None:
            uncertain += 1
        if cid not in cells:
            cells[cid] = _cell(cid, (LABEL_UNCERTAIN if cid is None else "(unnamed carrier)"),
                               policy_for(policies, cid), how)
        cell = cells[cid]
        if how != ATTRIBUTION_DECLARED and cell["attribution"] == ATTRIBUTION_DECLARED and cid:
            cell["attribution"] = how
        b = str(r.get("aging_bucket") or _aging.BUCKET_UNKNOWN)
        cell[b] = cell.get(b, 0) + 1
        cell["devices"] += 1
        if b in (_aging.BUCKET_FRESH, _aging.BUCKET_WARN):
            cell["within_window"] += 1
        try:
            owed = float(r.get("owed_to_vip") or 0.0)
        except (TypeError, ValueError):
            owed = 0.0
        cell["owed"] += owed
        if b == _aging.BUCKET_MISSED:
            cell["owed_missed"] += owed
    out = sorted(cells.values(),
                 key=lambda c: (-(c[_aging.BUCKET_MISSED]), str(c["label"]).lower()))
    for c in out:
        c["owed"] = round(c["owed"], 2)
        c["owed_missed"] = round(c["owed_missed"], 2)
        # THE LADDER THE CARRIER'S OWN WINDOW MAKES, so a screen cannot print one carrier's edges
        # over another carrier's devices.
        c["ladder"] = [{"key": k, "label": lab, "range": rng} for k, lab, rng in
                       _aging.bucket_ladder({"warn_after_days": c["warn_after_days"],
                                             "sell_within_days": c["sell_within_days"]})]
    return {"by_carrier": out,
            "devices": sum(c["devices"] for c in out),
            "within_window": sum(c["within_window"] for c in out),
            "missed": sum(c[_aging.BUCKET_MISSED] for c in out),
            "owed": round(sum(c["owed"] for c in out), 2),
            "carriers": len([c for c in out if c["carrier_id"]]),
            "carriers_with_no_declared_window": len([c for c in out if not c["declared"]]),
            "devices_with_no_carrier": uncertain,
            "basis": ("every unsold device handed in, aged as of today against the carrier's own "
                      "declared selling window. A device whose carrier is not declared is counted "
                      "in a row of its own, never added to a carrier that did not sell it.")}
