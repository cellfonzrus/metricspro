"""Unit: one physical store entered TWICE, under two spellings of its own address.

Owner, 2026-12-07, verbatim: *"fix the duplicate row issue"* — of the split in 957 Pennsylvania
Avenue's November profit and loss.

THE DEFECT, measured read-only on production the same day. Two seedings 47 minutes apart on
2026-08-05 left 19 of LuxeLink's 21 stores with TWO `commcalc.store_mapping` rows: a synthetic
`LUX-*` code and a short code from the feed. SEVENTEEN of those pairs carry the SAME
`store_address`, so the chain's code step folds both codes onto one canonical address and the money
meets. TWO pairs spell the address differently as well:

    '957 Pennsylvania Avenue'  (LUX-NY-PENN)    vs  '957 Pennsylvania Ave'  (957)
    '902 Avenue U'             (LUX-NY-AVENUEU) vs  '902 Ave U'             (Ave U)

Step 1 of the chain is EXACT address, so a spelling that exists as a row is authoritative for
itself: those two stores are two stores to every report that joins the sale feed to the books.

THE CLASS, and why §64 had never asked it. The home asked two identity questions and answered both
— `ambiguous_identities` ("one address, two codes", which the code step folds harmlessly) and
§70's `may_be_one_store` ("one name, two addresses", a relocation, decided per store-month). It
had never asked the third: *are these two canonical ADDRESSES one store?* Steps 4–7 of the chain
refuse an AMBIGUOUS key rather than picking a winner — correctly, because `3 Palisade Ave` and
`3 Broadway` share a leading number and are two different stores — but `_unambiguous` then DISCARDS
that evidence. The chain was right to refuse and wrong to stay silent: a refusal nobody is told
about is how this survived four months. `split_identities` is that discarded evidence, re-keyed on
postal orthography so the Palisade/Broadway pair is NOT a finding.

IT DETECTS; IT NEVER MERGES. Which spelling a tenant meant is the tenant's answer, and guessing
would move money on a coin-flip. `street_key` holds no tenant words at all (owner rule 2026-10-30)
— it is USPS-style street-type orthography, identical for every tenant. The repair is a config row:
`database/runbooks/store_identity_merge_luxelink_957_aveu.sql`. Index §64.6.

    python3 -m pytest tests/unit/test_one_store_two_spellings.py -q
"""
import pytest

from app.modules.account import store_identity as sid

# The live LuxeLink shapes, read read-only on 2026-12-07. Four rows, two stores.
SPLIT_957 = [
    {"store_code": "LUX-NY-PENN", "store_address": "957 Pennsylvania Avenue"},
    {"store_code": "957", "store_address": "957 Pennsylvania Ave"},
]
SPLIT_AVEU = [
    {"store_code": "LUX-NY-AVENUEU", "store_address": "902 Avenue U"},
    {"store_code": "Ave U", "store_address": "902 Ave U", "is_active": False},
]
# The HEALTHY shape, 17 of LuxeLink's 19 duplicated stores: two codes, ONE address.
HEALTHY = [
    {"store_code": "LUX-NY-UTICA", "store_address": "531 Utica Ave"},
    {"store_code": "Utica", "store_address": "531 Utica Ave"},
]


class TestItFindsTheSplitStore:
    def test_the_regression_957_pennsylvania(self):
        """THE REPORTED DEFECT. Before this function nothing in the app said this."""
        found = sid.split_identities(SPLIT_957)
        assert len(found) == 1
        assert found[0]["addresses"] == ["957 Pennsylvania Ave", "957 Pennsylvania Avenue"]
        assert found[0]["codes"] == ["957", "LUX-NY-PENN"]

    def test_the_regression_902_ave_u(self):
        found = sid.split_identities(SPLIT_AVEU)
        assert len(found) == 1
        assert found[0]["addresses"] == ["902 Ave U", "902 Avenue U"]

    def test_a_closed_store_is_still_reported(self):
        """902 Ave U shut on 29 Oct 2026. Its history still has to add up (§ACCOUNT-04 — a closed
        store with no identity once dropped $106,617.08), so closure is not a reason for silence."""
        assert sid.split_identities(SPLIT_AVEU)

    def test_both_findings_at_once_and_in_a_stable_order(self):
        found = sid.split_identities(SPLIT_957 + SPLIT_AVEU + HEALTHY)
        assert [e["street_key"] for e in found] == ["902 AVE U", "957 PENNSYLVANIA AVE"]

    def test_neither_sibling_question_can_see_it(self):
        """Which is why a third question had to be asked rather than an existing one widened."""
        idx = sid.store_identity_index(SPLIT_957)
        assert sid.ambiguous_identities(idx) == []
        assert sid.shared_identity_pairs(SPLIT_957) == set()


class TestItNeverReportsTwoDifferentStores:
    def test_the_same_street_number_on_two_streets_is_not_one_store(self):
        """The case `build_store_resolver`'s own docstring names, and the reason this is keyed on
        street orthography and NOT on `lead_num_key`."""
        assert sid.split_identities([{"store_code": "A", "store_address": "3 Palisade Ave"},
                                     {"store_code": "B", "store_address": "3 Broadway"}]) == []

    def test_and_lead_num_key_really_would_have_conflated_them(self):
        """So the test above is not vacuous."""
        assert sid.lead_num_key("3 Palisade Ave") == sid.lead_num_key("3 Broadway") == "3"

    def test_two_stores_on_the_same_street_are_not_one_store(self):
        assert sid.split_identities([{"store_code": "A", "store_address": "3352 W 26th St"},
                                     {"store_code": "B", "store_address": "3735 W 26th St"}]) == []

    def test_the_healthy_duplicate_shape_is_silent(self):
        """17 of the 19 pairs. Two codes at one address is the shape that already works, and
        `ambiguous_identities` already reports it."""
        assert sid.split_identities(HEALTHY) == []

    @pytest.mark.parametrize("rows", [None, [], [{}, {"store_address": ""}, None],
                                      [{"store_address": "   "}]])
    def test_nothing_raises_on_junk(self, rows):
        """A detector that crashes reports nothing, which is the state this replaced."""
        assert sid.split_identities(rows) == []


class TestTheStreetFoldIsOrthographyAndNotVocabulary:
    @pytest.mark.parametrize("a,b", [
        ("957 Pennsylvania Avenue", "957 Pennsylvania Ave"),
        ("12 Main Street", "12 Main St"),
        ("8 Ocean Boulevard", "8 Ocean Blvd"),
        ("40 North Broadway", "40 N Broadway"),
        ("1 Queens Parkway", "1 Queens Pkwy"),
    ])
    def test_the_two_spellings_fold_together(self, a, b):
        assert sid.street_key(a) == sid.street_key(b)

    def test_it_folds_token_by_token_not_by_substring(self):
        """The `control_purpose` substring bug: a street NAME that merely contains a type word must
        be untouched."""
        assert sid.street_key("12 Stratford Northgate") == "12 STRATFORD NORTHGATE"
        assert sid.street_key("8 Avenue St") == "8 AVE ST"

    def test_punctuation_case_and_accents_do_not_make_a_second_store(self):
        assert (sid.street_key("104-08 Lefferts Blvd.")
                == sid.street_key("104 08 lefferts boulevard"))

    def test_it_asks_the_tenant_nothing(self):
        """Owner rule 2026-10-30: a tenant's own words are a REQUIRED argument, never a default.
        This function takes none, because street-type orthography is not a tenant's vocabulary."""
        import inspect
        src = inspect.getsource(sid.split_identities) + inspect.getsource(sid.street_key)
        assert "org_id" not in src and "client" not in src

    def test_it_is_not_a_step_of_the_resolution_chain(self):
        """Guessing a merge would move money without being asked."""
        import inspect
        assert "street_key" not in inspect.getsource(sid.build_store_resolver)
