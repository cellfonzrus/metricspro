"""MAY THIS LINE BE SOLD WITH THIS SERIAL? — the ONE answer (index §POS-25).

OWNER ASK 2026-12-19, verbatim: *"when an item is set up with the option of a serial , then it should
give the option of scanning the imei number while making a sale , during the set up the compnay will
be asked if the imei numbers are tracked or not , if they are tracked then a full inventory of those
will be maintained, and everytime a sale is made and the item is not in the inventory then the sales
rep willhave to first receive then sell, the sale in the mean time will be suspended fo the employee
to come back and do it … in case an item is set up as serial and the company is set ups as serial
tracking , the admin should be able to make a specific item to not be tracked even if the company says
serial tracking, this is to give a receipt to the customer, in case the sales rep just makes that
receipt where the imei is in the system but the code of that item is used it should be flagged the
sales rep told not to make that sale an offered the product which was related to that imei"*.

★ THE MEASURED DEFECT, and it is the reason this file exists. ★
`pos.apply_sale_item_inventory` (mig 725) marks sold ANY unit carrying the line's serial:

    UPDATE pos.inventory_serial SET status = 'sold' … WHERE serial_number = NEW.serial_number

It never asks whether the LINE names that serial's product — so scanning unit A's IMEI onto a line
that names product B flips A to sold and leaves B's own stock untouched — and when the serial names no
unit at all its own comment is the whole policy: *"not found ⇒ unit wasn't tracked; the sale proceeds
(serials aren't validated at the register)"*. **Measured live 2026-12-19: 2 sale lines have ever
carried a serial, both at one tenant, and BOTH were rung with the serial not in inventory.** The two
cases the owner describes are not hypothetical; they are the only two that have ever happened.

THE CLASS, not the instance: **a serial is a fact about WHICH UNIT, and nobody asked it.** A movement
keyed on a serial alone is not a movement of the thing the line sold — it is a movement of whatever
else answers to that number.

WHAT THIS MODULE IS. PURE: no database, no HTTP, no imports of either. It is handed the declarations
and the rows and returns a verdict; the caller does the reading and the refusing. The same verdict is
asked by the register as the rep scans (so the refusal arrives BEFORE the sale is attempted) and by
`POST /pos/sales/checkout` (so the browser's answer is never the one that counts) — one answer, two
callers, never two rules.

★ THE TENANT'S DECLARATION IS A REQUIRED ARGUMENT ★ (owner directive 2026-10-30). `tracks_serials` has
no default: a caller that has not asked the org must not be able to answer. Its house value is OFF, so
a tenant that declares nothing behaves byte-identically to today — which is the owner's own scoping
(*"the end of the day closing at this time is not important for boost or ttoal as this is the secondary
system"*). OFF is a POLICY default, not a vocabulary default: what is tracked is a per-org switch, and
nothing here holds one tenant's words.

★ NO LOCKOUT ★ (index §22). Every refusal here is a refusal to sell a SERIAL-TRACKED unit the org
asked to be tracked. An org that does not track, a product that is not serialised, and a product the
admin exempted are all untouched — and a product row that could not be read fails CLOSED on a tracking
org and OPEN on one that does not track, because on the latter there was never a question to answer.
"""

# ── the verdicts ─────────────────────────────────────────────────────────────────────────────────────
# Each one is a different FACT about the line, and the caller's sentence differs for each. They are
# constants rather than literals so a caller cannot invent a sixth answer, and so a reader of the
# register and a reader of the checkout cannot spell the same verdict two ways.
NOT_TRACKED = "not_tracked"            # nothing to ask: the org, the product or the admin says so
OK = "ok"                              # a live unit of THIS product answers to this serial
SERIAL_REQUIRED = "serial_required"    # tracked, serialised, and nothing was scanned
WRONG_PRODUCT = "wrong_product"        # ★ the serial names a unit of ANOTHER product
RECEIVE_FIRST = "receive_first"        # ★ the serial names no unit — receive it, then sell
NOT_ON_HAND = "not_on_hand"            # the unit exists but is sold / adjusted out: NOT receivable
DUPLICATE_IN_CART = "duplicate_in_cart"  # the same unit rung twice on one sale
UNKNOWN_PRODUCT = "unknown_product"    # the line's product could not be read at all

#: The verdicts that let the line through. Everything else refuses.
ALLOWING = (NOT_TRACKED, OK)

#: Unit statuses `pos.apply_sale_item_inventory` is willing to move. Mirrored from mig 725's own
#: `status IN ('in_stock', 'in_transit')` rather than re-decided here: a gate that is stricter than the
#: movement it guards would refuse sales the database would have completed.
LIVE_STATUSES = ("in_stock", "in_transit")

#: The value `pos.products.inventory_type` carries for a unit-tracked product (mig 724's CHECK). A NULL
#: or anything else reads as standard: absence is not "serial".
SERIAL_TYPE = "serial"


def scanned(value):
    """The scanned value as this platform compares one: trimmed, never otherwise rewritten.

    Deliberately NOT a normaliser. §STOREOPS-12.4's lesson is that a glyph alias (Ø IS a zero) is a
    different thing from a look-alike (0/O), and the platform already has one IMEI key maker that knows
    the difference. Inventing a second normalisation here is exactly the duplicate the house forbids,
    so this trims and the CALLER keys its lookup with the existing one home.
    """
    return (value or "").strip()


def is_live(status):
    """Is this unit one the checkout trigger would move?"""
    return (status or "") in LIVE_STATUSES


def asks_for_a_serial(product, *, tracks_serials):
    """Is "which unit is this" a question for this line at all?

    THREE declarations, read in this order, and any one of them ends the question:
      1. the ORG — `tracks_serials`, the tenant's own switch (house value OFF);
      2. the PRODUCT — `inventory_type`, which has said `serial` or `standard` since mig 724;
      3. the ADMIN's per-item opt-out — `serial_exempt`, the owner's own exception, *"to give a
         receipt to the customer"*.
    """
    # TWO refusals, because there are two ways to not have asked. `tracks_serials` is keyword-only
    # with NO default on every public entry point, so OMITTING it is a TypeError the caller cannot
    # ship; passing it explicitly as None — the shape a failed config read produces — is this one. A
    # read that failed is not a declaration that said "no".
    if tracks_serials is None:
        raise ValueError("whether this org tracks serial numbers is required — ask the org, "
                         "never assume")
    if not tracks_serials:
        return False
    if (product or {}).get("serial_exempt"):
        return False
    return ((product or {}).get("inventory_type") or "standard") == SERIAL_TYPE


def _row(verdict, *, allowed, message, suspend=False, receive=None, unit_id=None,
         offer_product_id=None, note="", serial="", product_id=""):
    return {"verdict": verdict, "allowed": allowed, "message": message, "suspend": suspend,
            "receive": receive, "unit_id": unit_id, "offer_product_id": offer_product_id,
            "note": note, "serial": serial, "product_id": product_id}


def verdict(product, serial_value, unit, *, tracks_serials, unit_product=None, store_code=""):
    """The answer for ONE line.

    `product`      the line's own product row (`id`, `inventory_type`, `serial_exempt`, `short_name`)
    `serial_value` what was scanned or typed on the line
    `unit`         the `pos.inventory_serial` row this serial names, or None — ANY status, because
                   "sold already" and "never received" are different answers and only one of them may
                   be received
    `unit_product` the product row that unit belongs to, when the caller could read it: used only to
                   NAME the thing in the refusal, never to decide it
    `store_code`   the store ringing the sale, so a unit held elsewhere can be mentioned
    """
    pid = (product or {}).get("id") or ""
    sn = scanned(serial_value)

    if not asks_for_a_serial(product, tracks_serials=tracks_serials):
        return _row(NOT_TRACKED, allowed=True, message="", serial=sn, product_id=pid)

    name = (product or {}).get("short_name") or "this item"

    if not sn:
        return _row(SERIAL_REQUIRED, allowed=False, serial="", product_id=pid,
                    message=f"Scan the IMEI or serial for \u201c{name}\u201d before completing the "
                            f"sale \u2014 this company tracks every unit of it.")

    if unit is None:
        # ★ RECEIVE, THEN SELL. The sale is suspended rather than refused: the owner's own words are
        # *"the sale in the mean time will be suspended fo the employee to come back and do it"*, and
        # the register already keeps one suspended cart per terminal (§POS-01, mig 1088), so the cart
        # survives the trip to the inventory screen and nothing has to be re-rung.
        return _row(RECEIVE_FIRST, allowed=False, suspend=True, serial=sn, product_id=pid,
                    receive={"product_id": pid, "serial_number": sn},
                    message=f"{sn} is not in inventory yet. Receive it against \u201c{name}\u201d "
                            f"first \u2014 the sale is held for you and nothing has to be re-rung.")

    unit_pid = (unit or {}).get("product_id") or ""
    if unit_pid and pid and unit_pid != pid:
        # ★ THE OWNER'S CASE: *"told not to make that sale an offered the product which was related to
        # that imei"*. The other product is NAMED when the caller could read it and merely pointed at
        # when it could not — a read that failed must never turn a refusal into a sale.
        other = (unit_product or {}).get("short_name")
        which = f"\u201c{other}\u201d" if other else "another item"
        return _row(WRONG_PRODUCT, allowed=False, serial=sn, product_id=pid,
                    offer_product_id=unit_pid,
                    message=f"{sn} is {which} in inventory, not \u201c{name}\u201d. Do not ring this "
                            f"sale \u2014 remove the line and add {which} instead.")

    if not is_live((unit or {}).get("status")):
        # Receiving it again would plant the duplicate §11b's landing guard exists to stop, so this is
        # deliberately NOT offered for receiving.
        return _row(NOT_ON_HAND, allowed=False, serial=sn, product_id=pid,
                    message=f"{sn} is in inventory but not on hand (it reads "
                            f"\u201c{(unit or {}).get('status') or 'unknown'}\u201d). Check it on the "
                            f"inventory screen before selling it again.")

    # A stock LOCATION belief must never stop a cash sale: transfers happen and counts drift, and a
    # register that refuses real money over a store code is a worse defect than a movement to report.
    # §11b's integrity report already carries this class of finding.
    held = (unit or {}).get("store_code") or ""
    note = ""
    if store_code and held and held != store_code:
        note = f"{sn} is on hand at {held}, not {store_code} \u2014 the sale will move it anyway."
    return _row(OK, allowed=True, message="", unit_id=(unit or {}).get("id"), note=note,
                serial=sn, product_id=pid)


def cart_verdicts(lines, products_by_id, units_by_serial, *, tracks_serials, store_code="",
                  products_by_unit=None):
    """Every line of the cart, asked in order.

    One serial may not be rung twice on one sale: the trigger would move one unit and the second line
    would sell nothing, which is how a count goes wrong silently.
    """
    out, seen = [], set()
    for line in (lines or []):
        line = line if isinstance(line, dict) else {}
        pid = line.get("product_id") or ""
        sn = scanned(line.get("serial_number"))
        prod = (products_by_id or {}).get(pid)
        if prod is None:
            # Fails CLOSED while the org tracks, OPEN while it does not — on a non-tracking org there
            # was never a question, so an unreadable product row must not stop the till.
            if asks_for_a_serial({"inventory_type": SERIAL_TYPE}, tracks_serials=tracks_serials):
                out.append(_row(UNKNOWN_PRODUCT, allowed=False, serial=sn, product_id=pid,
                                message="This line's product could not be read, so the unit it sells "
                                        "cannot be checked. Remove the line and add it again."))
            else:
                out.append(_row(NOT_TRACKED, allowed=True, message="", serial=sn, product_id=pid))
            continue
        unit = (units_by_serial or {}).get(sn) if sn else None
        row = verdict(prod, sn, unit, tracks_serials=tracks_serials, store_code=store_code,
                      unit_product=(products_by_unit or {}).get((unit or {}).get("product_id") or ""))
        if sn and row["verdict"] == OK and sn in seen:
            row = _row(DUPLICATE_IN_CART, allowed=False, serial=sn, product_id=pid,
                       message=f"{sn} is already on this sale. One unit cannot be sold twice \u2014 "
                               f"scan the second unit's own IMEI.")
        if sn and row["verdict"] == OK:
            seen.add(sn)
        out.append(row)
    return out


def blockers(rows):
    """What stops this sale, and whether the cart should be held for a receive.

    `suspend` is true when ANY line needs receiving first: that is the one refusal whose remedy is a
    trip to another screen, and the cart has to survive it.
    """
    bad = [r for r in (rows or []) if not r.get("allowed")]
    return {"blocked": bool(bad),
            "suspend": any(r.get("suspend") for r in bad),
            "reasons": [{"verdict": r["verdict"], "serial": r.get("serial", ""),
                         "product_id": r.get("product_id", ""), "message": r["message"],
                         "offer_product_id": r.get("offer_product_id"),
                         "receive": r.get("receive")} for r in bad]}


def sentence(verdicts):
    """One line a person can read, for a till that has no room for a table."""
    b = blockers(verdicts)
    if not b["blocked"]:
        notes = [r["note"] for r in (verdicts or []) if r.get("note")]
        return notes[0] if notes else ""
    if len(b["reasons"]) == 1:
        return b["reasons"][0]["message"]
    return (f"{len(b['reasons'])} lines cannot be sold as they stand \u2014 "
            f"{b['reasons'][0]['message']}")
