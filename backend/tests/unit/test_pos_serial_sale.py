"""MAY THIS LINE BE SOLD WITH THIS SERIAL? (index §POS-25, owner ask 2026-12-19)

Written FAILING first. Owner, verbatim: *"when an item is set up with the option of a serial, then it
should give the option of scanning the imei number while making a sale … everytime a sale is made and
the item is not in the inventory then the sales rep willhave to first receive then sell, the sale in
the mean time will be suspended fo the employee to come back and do it … in case the sales rep just
makes that receipt where the imei is in the system but the code of that item is used it should be
flagged the sales rep told not to make that sale an offered the product which was related to that
imei"*.

THE MEASURED DEFECT this exists to close: `pos.apply_sale_item_inventory` marks ANY unit carrying the
line's serial as sold — it never asks whether the line names that serial's product — and when the
serial names no unit at all the sale proceeds in silence ("not found ⇒ unit wasn't tracked"). Live,
2026-12-19: 2 sale lines have ever carried a serial and BOTH were sold with the serial not in
inventory.
"""
import pytest

from app.modules.pos import serial_sale as ss


# A product the org sells. `serial_exempt` is the admin's per-item opt-out (owner: *"the admin should
# be able to make a specific item to not be tracked even if the company says serial tracking, this is
# to give a receipt to the customer"*).
def product(pid="p-phone", inventory_type="serial", serial_exempt=False, name="A17 128GB"):
    return {"id": pid, "inventory_type": inventory_type, "serial_exempt": serial_exempt,
            "short_name": name}


def unit(serial="356938035643809", pid="p-phone", status="in_stock", store="B-1115"):
    return {"id": "u-1", "serial_number": serial, "imei": serial, "product_id": pid,
            "status": status, "store_code": store}


# ── the declaration is a REQUIRED argument ───────────────────────────────────────────────────────────
class TestTheDeclarationIsRequired:
    def test_tracking_is_not_defaulted(self):
        # Every feature is for every tenant, and a tenant's own declaration is never a default with
        # house words behind it. A caller that has not asked the org must not be able to answer.
        with pytest.raises(TypeError):
            ss.verdict(product(), "356938035643809", unit())      # no `tracks_serials`

    def test_a_none_declaration_refuses_rather_than_guessing(self):
        with pytest.raises(ValueError, match="whether this org tracks serial numbers is required"):
            ss.verdict(product(), "356938035643809", unit(), tracks_serials=None)


# ── nothing declared means nothing changes ───────────────────────────────────────────────────────────
class TestAnOrgThatDoesNotTrack:
    def test_a_serial_product_sells_exactly_as_today(self):
        v = ss.verdict(product(), "", None, tracks_serials=False)
        assert v["verdict"] == ss.NOT_TRACKED
        assert v["allowed"] is True
        assert v["suspend"] is False

    def test_even_with_a_serial_that_names_nothing(self):
        # Boost and Total run this as a SECONDARY system; their tills must behave byte-identically.
        v = ss.verdict(product(), "99999999999", None, tracks_serials=False)
        assert v["verdict"] == ss.NOT_TRACKED and v["allowed"] is True

    def test_and_with_a_serial_belonging_to_another_product(self):
        v = ss.verdict(product(), "356938035643809", unit(pid="p-other"), tracks_serials=False)
        assert v["allowed"] is True


class TestWhatIsNotAskedEvenWhenTheOrgTracks:
    def test_a_standard_product_is_not_a_serial_question(self):
        v = ss.verdict(product(inventory_type="standard"), "", None, tracks_serials=True)
        assert v["verdict"] == ss.NOT_TRACKED and v["allowed"] is True

    def test_an_item_the_admin_exempted_is_not_asked(self):
        # The owner's own reason, kept in the code: so a receipt can still be handed over.
        v = ss.verdict(product(serial_exempt=True), "", None, tracks_serials=True)
        assert v["verdict"] == ss.NOT_TRACKED and v["allowed"] is True

    def test_an_exempt_item_is_not_asked_even_with_a_foreign_serial(self):
        v = ss.verdict(product(serial_exempt=True), "356938035643809", unit(pid="p-other"),
                       tracks_serials=True)
        assert v["allowed"] is True

    def test_a_missing_inventory_type_reads_as_standard(self):
        # pos.products.inventory_type is nullable; absence is not "serial".
        v = ss.verdict({"id": "p", "short_name": "x"}, "", None, tracks_serials=True)
        assert v["verdict"] == ss.NOT_TRACKED


# ── the four refusals ────────────────────────────────────────────────────────────────────────────────
class TestTheRefusals:
    def test_a_tracked_item_with_no_serial_asks_for_one(self):
        v = ss.verdict(product(), "", None, tracks_serials=True)
        assert v["verdict"] == ss.SERIAL_REQUIRED
        assert v["allowed"] is False and v["suspend"] is False
        assert "scan" in v["message"].lower()

    def test_whitespace_is_not_a_serial(self):
        assert ss.verdict(product(), "   ", None, tracks_serials=True)["verdict"] == ss.SERIAL_REQUIRED

    def test_a_serial_in_inventory_under_another_product_is_refused_and_names_it(self):
        # ★ THE OWNER'S CASE ★ — "offered the product which was related to that imei".
        other = unit(pid="p-other")
        v = ss.verdict(product(), "356938035643809", other, tracks_serials=True,
                       unit_product={"id": "p-other", "short_name": "A17 256GB"})
        assert v["verdict"] == ss.WRONG_PRODUCT
        assert v["allowed"] is False and v["suspend"] is False
        assert v["offer_product_id"] == "p-other"
        assert "A17 256GB" in v["message"]

    def test_the_wrong_product_refusal_still_works_when_the_other_product_cannot_be_read(self):
        # A read that failed must not turn a refusal into a sale. The sentence degrades, the gate does not.
        v = ss.verdict(product(), "356938035643809", unit(pid="p-other"), tracks_serials=True)
        assert v["verdict"] == ss.WRONG_PRODUCT and v["allowed"] is False
        assert v["offer_product_id"] == "p-other"

    def test_a_serial_that_names_nothing_suspends_the_sale_to_be_received_first(self):
        v = ss.verdict(product(), "356938035643809", None, tracks_serials=True)
        assert v["verdict"] == ss.RECEIVE_FIRST
        assert v["allowed"] is False
        assert v["suspend"] is True                   # ★ the owner's "suspended … come back and do it"
        assert v["receive"] == {"product_id": "p-phone", "serial_number": "356938035643809"}

    def test_a_unit_already_sold_is_refused_and_NOT_offered_for_receiving(self):
        # Receiving it again would plant a duplicate, which §11b's guard exists to stop.
        v = ss.verdict(product(), "356938035643809", unit(status="sold"), tracks_serials=True)
        assert v["verdict"] == ss.NOT_ON_HAND
        assert v["allowed"] is False and v["suspend"] is False and v["receive"] is None

    def test_a_unit_adjusted_out_is_refused_the_same_way(self):
        v = ss.verdict(product(), "356938035643809", unit(status="adjusted_out"), tracks_serials=True)
        assert v["verdict"] == ss.NOT_ON_HAND and v["allowed"] is False


# ── the sale that goes through ───────────────────────────────────────────────────────────────────────
class TestTheSaleThatGoesThrough:
    def test_a_live_unit_of_this_product_sells(self):
        v = ss.verdict(product(), "356938035643809", unit(), tracks_serials=True)
        assert v["verdict"] == ss.OK and v["allowed"] is True and v["suspend"] is False
        assert v["unit_id"] == "u-1"

    def test_an_in_transit_unit_sells_too(self):
        # mig 725's own trigger treats in_transit as sellable; this gate does not narrow that.
        v = ss.verdict(product(), "356938035643809", unit(status="in_transit"), tracks_serials=True)
        assert v["verdict"] == ss.OK and v["allowed"] is True

    def test_a_unit_live_at_another_store_sells_but_says_so(self):
        # A stock-LOCATION belief must never stop a cash sale: transfers happen and counts drift. The
        # movement is reported (§11b's integrity report already carries the class), never refused.
        v = ss.verdict(product(), "356938035643809", unit(store="B-2778"), tracks_serials=True,
                       store_code="B-1115")
        assert v["verdict"] == ss.OK and v["allowed"] is True
        assert v["note"] and "B-2778" in v["note"]

    def test_no_note_when_the_unit_is_at_this_store(self):
        v = ss.verdict(product(), "356938035643809", unit(store="B-1115"), tracks_serials=True,
                       store_code="B-1115")
        assert v["verdict"] == ss.OK and not v["note"]


# ── the serial is matched the way the rest of the platform matches one ───────────────────────────────
class TestHowASerialIsCompared:
    def test_surrounding_space_is_ignored(self):
        v = ss.verdict(product(), "  356938035643809  ", unit(), tracks_serials=True)
        assert v["verdict"] == ss.OK

    def test_the_scanned_value_is_reported_normalised(self):
        assert ss.scanned("  356938035643809 ") == "356938035643809"
        assert ss.scanned(None) == ""
        assert ss.scanned(" ") == ""


# ── a whole cart, so a caller cannot ask about one line and ship the rest ────────────────────────────
class TestTheWholeCart:
    def test_every_line_is_asked_about(self):
        lines = [{"product_id": "p-phone", "serial_number": "356938035643809"},
                 {"product_id": "p-case", "serial_number": ""}]
        products = {"p-phone": product(), "p-case": product("p-case", "standard", name="Case")}
        v = ss.cart_verdicts(lines, products, {"356938035643809": unit()}, tracks_serials=True)
        assert [r["verdict"] for r in v] == [ss.OK, ss.NOT_TRACKED]

    def test_a_line_naming_a_product_that_could_not_be_read_is_refused_not_skipped(self):
        # Fails CLOSED on a tracked org: a product we cannot read is a product we cannot clear.
        v = ss.cart_verdicts([{"product_id": "p-ghost", "serial_number": "x"}], {}, {},
                             tracks_serials=True)
        assert v[0]["verdict"] == ss.UNKNOWN_PRODUCT and v[0]["allowed"] is False

    def test_the_same_org_that_does_not_track_still_sells_an_unreadable_product(self):
        v = ss.cart_verdicts([{"product_id": "p-ghost", "serial_number": "x"}], {}, {},
                             tracks_serials=False)
        assert v[0]["allowed"] is True

    def test_one_serial_may_not_be_rung_twice_in_one_cart(self):
        lines = [{"product_id": "p-phone", "serial_number": "356938035643809"},
                 {"product_id": "p-phone", "serial_number": "356938035643809"}]
        v = ss.cart_verdicts(lines, {"p-phone": product()}, {"356938035643809": unit()},
                             tracks_serials=True)
        assert v[0]["verdict"] == ss.OK
        assert v[1]["verdict"] == ss.DUPLICATE_IN_CART and v[1]["allowed"] is False

    def test_blockers_names_every_refusal_and_whether_to_suspend(self):
        lines = [{"product_id": "p-phone", "serial_number": ""},
                 {"product_id": "p-2", "serial_number": "999"}]
        products = {"p-phone": product(), "p-2": product("p-2")}
        rows = ss.cart_verdicts(lines, products, {}, tracks_serials=True)
        b = ss.blockers(rows)
        assert b["blocked"] is True
        assert b["suspend"] is True                   # one line needs receiving first
        assert len(b["reasons"]) == 2

    def test_a_clear_cart_blocks_nothing(self):
        rows = ss.cart_verdicts([{"product_id": "p-phone", "serial_number": "356938035643809"}],
                                {"p-phone": product()}, {"356938035643809": unit()},
                                tracks_serials=True)
        b = ss.blockers(rows)
        assert b["blocked"] is False and b["suspend"] is False and b["reasons"] == []
