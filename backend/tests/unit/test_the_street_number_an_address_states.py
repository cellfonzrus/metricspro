"""Unit: what street number does an address state?

Index §STOREOPS-20. Found live 2026-12-16 on house store B-3565.

Once the owner's own address list reached the roster, the sweep resolved
"3565 Broadway, New York, NY 10031" to "inside Key Beverage and Liquor, 6542 Broadway Ave,
Cleveland, OH 44105, USA" — a real wireless shop 460 miles away — and cached its 4.9 over 111
reviews as this store's. The drift guard exists to refuse exactly that and did not fire, because it
read the number at the START of the string and Google had put a prose prefix in front of the street
line. A guard that cannot SEE a number cannot refuse a mismatch, and this one fails OPEN, so being
blind is indistinguishable from agreeing.

THE CLASS: a formatted address is a comma-separated list of parts, and the street line is whichever
part BEGINS with a number — not necessarily the first.
"""
import pytest

from app.modules.storeops.google_reviews import street_number, wrong_street_number


class TestTheNumberAnAddressStates:
    @pytest.mark.parametrize("addr,expected", [
        # The contract this function already had — re-proved so the repair cannot regress it.
        ("1115 Liberty Ave", "1115"),
        ("104-08 Lefferts Blvd", "104-08"),                     # Queens numbers ARE hyphenated
        ("1115 Liberty Ave, Brooklyn, NY 11208, USA", "1115"),  # never the ZIP
        ("Cherry Hill Mall", ""),
        ("", ""),
        # The defect: the street line is not always the first part.
        ("inside Key Beverage and Liquor, 6542 Broadway Ave, Cleveland, OH 44105, USA", "6542"),
        ("Unit A, 1710 W 4th St, Wilmington, DE 19805, USA", "1710"),
        ("2nd Floor, 509 Nostrand Ave, Brooklyn, NY", "509"),
        # A part naming a unit rather than a door does not begin with a bare number.
        ("Suite 200, 418 Uniondale Ave, Uniondale, NY 11553", "418"),
    ])
    def test_it_reads_the_street_line_wherever_it_sits(self, addr, expected):
        assert street_number(addr) == expected

    def test_none_is_not_a_crash(self):
        assert street_number(None) == ""


class TestTheGuardRefusesADriftedMatch:
    def test_the_live_defect_manhattan_never_accepts_cleveland(self):
        assert wrong_street_number(
            "3565 Broadway, New York, NY 10031",
            "inside Key Beverage and Liquor, 6542 Broadway Ave, Cleveland, OH 44105, USA") is True

    def test_the_neighbouring_business_it_was_written_for_still_refuses(self):
        assert wrong_street_number(
            "1115 Liberty Ave", "WIRELESS WORLD, 113-03 Liberty Ave, Queens, NY") is True

    def test_the_owners_own_60th_street_neighbour_still_refuses(self):
        assert wrong_street_number(
            "1 S 60th St, Philadelphia, PA 19139", "11 S 60th St, Philadelphia, PA 19139, USA") is True

    @pytest.mark.parametrize("asked,answered", [
        ("6507 Castor Avenue", "6507 Castor Ave, Philadelphia, PA 19149, USA"),
        ("3565 Broadway, New York, NY 10031", "inside Lobby, 3565 Broadway, New York, NY 10031, USA"),
        ("104-08 Lefferts Blvd", "104-08 Lefferts Blvd, South Richmond Hill, NY 11419, USA"),
    ])
    def test_an_agreement_is_permitted_prefix_or_no_prefix(self, asked, answered):
        assert wrong_street_number(asked, answered) is False

    @pytest.mark.parametrize("asked,answered", [
        ("Cherry Hill Mall", "1 S 60th St, Philadelphia, PA"),
        ("1 S 60th St", "Cherry Hill Mall, NJ"),
    ])
    def test_a_number_less_address_is_left_to_the_other_checks(self, asked, answered):
        """Documented, deliberate: with no number on one side there is no comparison to make, so the
        postal-address check decides. Stated here because it means the guard fails OPEN — which is
        precisely why it must never be blind to a number that IS there."""
        assert wrong_street_number(asked, answered) is False
